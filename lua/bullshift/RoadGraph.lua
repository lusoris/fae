-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Road graph, route planning, route checks and replanning for the bullshift mod (work package P06, issues 155 and 157).
--
-- A graph belongs to one map, named when it is made. Nodes are map positions
-- `{ east = <m>, north = <m> }` (lua/bullshift/Units.lua). Edges are directed road
-- links with a length, a usable width and a height clearance, all in metres.
-- An edge is never more than `LENGTH_SLACK` (1e-6 m, rounding in the input)
-- shorter than the straight line between its nodes: a shorter one is a
-- measurement error. Two nodes whose straight line is too large for a double
-- take no edge.
--
-- `route` finds the shortest route for a vehicle of a given width and height
-- with Dijkstra's algorithm over a binary heap (handoff/evidence/recovered-early/
-- 28-geospatial-and-routing.md, section 5: binary heap Dijkstra or A* as the
-- sparse road baseline). It orders the search by the length driven so far and
-- estimates no length left to drive, so an edge up to `LENGTH_SLACK` shorter
-- than its straight line cannot make it miss the shortest route. It uses
-- only open edges wide and high enough for the vehicle, so every route it
-- returns is valid for that vehicle (issue 155). Of two equally long ways to a
-- node the search keeps the one it finds first: it visits nodes by the length
-- driven so far, and nodes at the same length in the order it reached them,
-- taking a node's edges in the order they were added. So the same graph and
-- request give the same route, but which of two equal roads wins depends on
-- their legs, not only on which was added first.
--
-- Every change to an edge (`changeEdge`, `closeEdge`, `reopenEdge`) gives that edge a new
-- revision from the graph's counter. A route records the revision of each edge
-- it uses, and `checkRoute` refuses a route one of whose edges changed, closed
-- or no longer fits the vehicle, naming the edge (VS09, issue 157). A change to
-- an edge the route does not use leaves it valid, so a road edit invalidates
-- the affected routes only (same file, section 4, step 6: changes invalidate
-- the path receipts they touch). A route names its map, not the graph it was
-- planned on: another graph of the same map whose edges have the same ids and
-- revisions takes it too, so a caller that builds a graph again must plan its
-- routes again. `progress` measures a vehicle on a route from the first occurrence
-- of the edge it is on and the metres along it. It reports when the vehicle left
-- the route and refuses travel beyond the recorded length.
-- `reopenEdge` opens a closed edge again, as when a dynamic obstacle clears.
-- `replan` plans again from the edge a vehicle stands on after a change failed
-- its route or after it left the route, and names manual guidance as the
-- fallback when the vehicle cannot go on by itself (issue 157).
--
-- Not known until the P01 game probe and the P06 import (issue 154): the road
-- splines, widths, clearances and lane directions the game reports, and how a
-- game position is matched to an edge. Turns that depend on the approach edge
-- are not modelled yet.
--
-- Every function returns a result or `nil` plus a reason and never raises. A
-- graph, node position, edge, vehicle or route with a metatable is refused before a field is
-- read, since reading it could run code; so are the edges and revisions of a
-- route where they are read. Lengths are added as floats, so Lua 5.4 integers
-- do not wrap.
--
-- The module touches no game API, so it runs under Lua 5.1, LuaJIT and Lua 5.4
-- outside the game. Load lua/bullshift/Units.lua first: with the game's `source()`
-- that defines the global this module reads. Loaded with `source()` this module
-- defines the global `BullShiftRoadGraph`; loaded with `dofile` it also returns the
-- table.

local Units = BullShiftUnits or error("load lua/bullshift/Units.lua before lua/bullshift/RoadGraph.lua")

local RoadGraph = {}

--- Most nodes and edges one graph holds; they bound the planner's work.
RoadGraph.MAX_NODES = 65536
RoadGraph.MAX_EDGES = 262144
--- Largest revision: above 2^53 - 1 a double cannot represent revision + 1.
RoadGraph.MAX_REVISION = 9007199254740991
--- How far below the straight line an edge length may read, for rounding in the input (metres).
RoadGraph.LENGTH_SLACK = 1e-6

--- Private key that marks a table as a graph made by `new`.
local GRAPH = {}

--- Report whether a value is a non-empty string.
local function isText(value)
    return type(value) == "string" and value ~= ""
end

--- Report whether a value is a finite number above zero.
local function isPositive(value)
    return type(value) == "number" and value == value and value > 0 and value ~= math.huge
end

--- Refuse a table with a metatable without reading a field; nil for any other value.
local function metatableProblem(value, what)
    if type(value) == "table" and getmetatable(value) ~= nil then
        return what .. " must be a plain table without a metatable"
    end
    return nil
end

--- Return a caller's value as text for a reason; a table or userdata only by its type, as tostring could raise.
local function shown(value)
    local kind = type(value)
    if kind == "table" or kind == "userdata" then
        return "a " .. kind
    end
    return tostring(value)
end

--- Check that a value is a graph made by `new`; nil when it is, else the reason.
local function graphProblem(graph)
    local problem = metatableProblem(graph, "graph")
    if problem ~= nil then
        return problem
    end
    if type(graph) ~= "table" or graph[GRAPH] ~= true then
        return "graph must be a road graph made by RoadGraph.new"
    end
    return nil
end

--- Name the end the graph does not hold, `from` first, as the reason for an edge or route between the two.
local function missingNode(graph, from, to)
    local missing = to
    if graph.nodes[from] == nil then
        missing = from
    end
    return "node " .. shown(missing) .. " is not in the graph"
end

--- Make an empty graph for the map named `mapId`. Returns the graph, or nil and the reason.
function RoadGraph.new(mapId)
    if not isText(mapId) then
        return nil, "map id must be a non-empty string"
    end
    return { [GRAPH] = true, mapId = mapId, nodes = {}, nodeCount = 0, edges = {}, edgeCount = 0, outgoing = {},
        revision = 0 }
end

--- Add a node at a map position. Returns true, or nil and the reason (bad id or position, a repeated id, the cap).
function RoadGraph.addNode(graph, id, position)
    local problem = graphProblem(graph)
    if problem ~= nil then
        return nil, problem
    end
    if not isText(id) then
        return nil, "node id must be a non-empty string"
    end
    if graph.nodes[id] ~= nil then
        return nil, "node " .. id .. " is already in the graph"
    end
    if graph.nodeCount >= RoadGraph.MAX_NODES then
        return nil, "graph holds " .. RoadGraph.MAX_NODES .. " nodes, the most it takes"
    end
    problem = metatableProblem(position, "node position")
    if problem ~= nil then
        return nil, problem
    end
    if Units.distance(position, position) == nil then -- Units refuses a position without finite east and north
        return nil, "node " .. id .. ": map position must have finite east and north in metres"
    end
    graph.nodes[id] = { east = position.east, north = position.north }
    graph.nodeCount = graph.nodeCount + 1
    graph.outgoing[id] = {}
    return true
end

--- Check an edge's length, width and height against its nodes; nil when they fit, else the reason.
local function measureProblem(graph, id, from, to, fields)
    if not isPositive(fields.length) or not isPositive(fields.width) or not isPositive(fields.height) then
        return "edge " .. id .. ": length, width and height must be finite numbers above zero"
    end
    local straight, reason = Units.distance(graph.nodes[from], graph.nodes[to])
    if straight == nil then
        return "edge " .. id .. ": " .. reason
    end
    if fields.length < straight - RoadGraph.LENGTH_SLACK then
        return "edge " .. id .. ": length " .. fields.length .. " is shorter than the straight line " .. straight
    end
    return nil
end

--- Give an edge the next revision of the graph. Returns the revision, or nil and the reason at MAX_REVISION.
local function nextRevision(graph)
    if graph.revision >= RoadGraph.MAX_REVISION then
        return nil, "graph revisions are used up; a change would reuse an old revision"
    end
    graph.revision = graph.revision + 1
    return graph.revision
end

--- Add a directed edge { id, from, to, length, width, height } between two nodes of the graph.
-- Refused: a bad or repeated id, an unknown node, an edge from a node to itself, a length, width or height that is
-- not a finite number above zero, a length more than LENGTH_SLACK below the straight line between the nodes, nodes
-- whose straight line is too large for a double, an edge table with a metatable, and the cap.
-- Returns the edge's revision, or nil and the reason; a refusal changes nothing.
function RoadGraph.addEdge(graph, spec)
    local problem = graphProblem(graph) or metatableProblem(spec, "edge")
    if problem ~= nil then
        return nil, problem
    end
    if type(spec) ~= "table" or not isText(spec.id) then
        return nil, "edge must be a table with a non-empty string id"
    end
    if graph.edges[spec.id] ~= nil then
        return nil, "edge " .. spec.id .. " is already in the graph"
    end
    if graph.nodes[spec.from] == nil or graph.nodes[spec.to] == nil then
        return nil, "edge " .. spec.id .. ": " .. missingNode(graph, spec.from, spec.to)
    end
    if spec.from == spec.to then
        return nil, "edge " .. spec.id .. " must join two different nodes"
    end
    if graph.edgeCount >= RoadGraph.MAX_EDGES then
        return nil, "graph holds " .. RoadGraph.MAX_EDGES .. " edges, the most it takes"
    end
    problem = measureProblem(graph, spec.id, spec.from, spec.to, spec)
    if problem ~= nil then
        return nil, problem
    end
    local revision, reason = nextRevision(graph)
    if revision == nil then
        return nil, reason
    end
    local edge = { id = spec.id, from = spec.from, to = spec.to, length = spec.length + 0.0,
        width = spec.width, height = spec.height, closed = false, revision = revision, order = graph.edgeCount + 1 }
    graph.edges[spec.id] = edge
    graph.edgeCount = edge.order
    local out = graph.outgoing[spec.from]
    out[#out + 1] = edge
    return revision
end

--- Look up an open or closed edge by id; nil and the reason when there is none.
local function liveEdge(graph, id)
    local problem = graphProblem(graph)
    if problem ~= nil then
        return nil, problem
    end
    local edge = graph.edges[id]
    if edge == nil then
        return nil, "no edge " .. shown(id) .. " in the graph"
    end
    return edge
end

--- Check that edge changes are a plain table naming length, width or height and nothing else; nil when they are, else
-- the reason.
local function changesProblem(changes)
    local problem = metatableProblem(changes, "edge changes")
    if problem ~= nil then
        return problem
    end
    if type(changes) ~= "table" then
        return "edge changes must be a table"
    end
    if next(changes) == nil then
        return "edge changes must name length, width or height"
    end
    for name in pairs(changes) do -- bound: three fields, the first other name returns
        if name ~= "length" and name ~= "width" and name ~= "height" then
            return "edge changes may name length, width and height only, not " .. shown(name)
        end
    end
    return nil
end

--- Change an edge's length, width or height (`changes` names the fields that change), as a road edit or a
-- placement change does. The edge gets a new revision, so every route over it fails `checkRoute`.
-- Returns the new revision, or nil and the reason (unknown edge, no field or another field named, values `addEdge`
-- refuses); a refusal changes nothing.
function RoadGraph.changeEdge(graph, id, changes)
    local edge, problem = liveEdge(graph, id)
    if edge == nil then
        return nil, problem
    end
    problem = changesProblem(changes)
    if problem ~= nil then
        return nil, problem
    end
    local fields = {}
    for _, name in ipairs({ "length", "width", "height" }) do -- bound: three fields
        fields[name] = changes[name] == nil and edge[name] or changes[name]
    end
    problem = measureProblem(graph, id, edge.from, edge.to, fields)
    if problem ~= nil then
        return nil, problem
    end
    local revision, reason = nextRevision(graph)
    if revision == nil then
        return nil, reason
    end
    edge.length, edge.width, edge.height, edge.revision = fields.length + 0.0, fields.width, fields.height, revision
    return revision
end

--- Close an edge, as a road closure does: `route` no longer uses it and every route over it fails `checkRoute`.
-- Returns the edge's new revision, or nil and the reason (unknown edge, already closed, revisions used up).
function RoadGraph.closeEdge(graph, id)
    local edge, problem = liveEdge(graph, id)
    if edge == nil then
        return nil, problem
    end
    if edge.closed then
        return nil, "edge " .. id .. " is already closed"
    end
    local revision, reason = nextRevision(graph)
    if revision == nil then
        return nil, reason
    end
    edge.closed, edge.revision = true, revision
    return revision
end

--- Open a closed edge again, as when a dynamic obstacle clears: `route` may use it again. The edge gets a new
-- revision, so routes planned while it was closed keep holding and routes planned before the closure stay failed.
-- Returns the edge's new revision, or nil and the reason (unknown edge, already open, revisions used up).
function RoadGraph.reopenEdge(graph, id)
    local edge, problem = liveEdge(graph, id)
    if edge == nil then
        return nil, problem
    end
    if not edge.closed then
        return nil, "edge " .. id .. " is already open"
    end
    local revision, reason = nextRevision(graph)
    if revision == nil then
        return nil, reason
    end
    edge.closed, edge.revision = false, revision
    return revision
end

--- Return a copy of the edge with this id, or nil and the reason.
function RoadGraph.edge(graph, id)
    local edge, problem = liveEdge(graph, id)
    if edge == nil then
        return nil, problem
    end
    return { id = edge.id, from = edge.from, to = edge.to, length = edge.length, width = edge.width,
        height = edge.height, closed = edge.closed, revision = edge.revision }
end

--- Check a vehicle { width, height } in metres; nil when it fits the rules, else the reason.
local function vehicleProblem(vehicle)
    local problem = metatableProblem(vehicle, "vehicle")
    if problem ~= nil then
        return problem
    end
    if type(vehicle) ~= "table" or not isPositive(vehicle.width) or not isPositive(vehicle.height) then
        return "vehicle must have a width and a height that are finite numbers above zero"
    end
    return nil
end

--- Report whether a vehicle may use an edge: open, wide and high enough.
local function usable(edge, vehicle)
    return not edge.closed and vehicle.width <= edge.width and vehicle.height <= edge.height
end

--- Report whether heap entry a comes before entry b: lower key (the length driven so far) first, then earlier push.
local function before(a, b)
    return a.key < b.key or (a.key == b.key and a.seq < b.seq)
end

--- Push an entry onto a binary heap (array from 1).
local function heapPush(heap, entry)
    local index = #heap + 1
    heap[index] = entry
    while index > 1 do -- bound: log2 of the heap size steps
        local parent = math.floor(index / 2)
        if not before(heap[index], heap[parent]) then
            break
        end
        heap[index], heap[parent] = heap[parent], heap[index]
        index = parent
    end
end

--- Pop the first entry of a binary heap; nil when it is empty.
local function heapPop(heap)
    local size = #heap
    if size == 0 then
        return nil
    end
    local top = heap[1]
    heap[1] = heap[size]
    heap[size] = nil
    size = size - 1
    local index = 1
    while 2 * index <= size do -- bound: log2 of the heap size steps
        local child = 2 * index
        if child < size and before(heap[child + 1], heap[child]) then
            child = child + 1
        end
        if not before(heap[child], heap[index]) then
            break
        end
        heap[index], heap[child] = heap[child], heap[index]
        index = child
    end
    return top
end

--- Run Dijkstra's algorithm from `from` to `to`; return the table of the edge each reached node was reached by, and
-- the distance. A node is final when it is first popped: every edge length is above zero and no estimate is added.
local function search(graph, from, to, vehicle)
    local best, via, done = { [from] = 0 }, {}, {}
    local heap, seq = {}, 0
    heapPush(heap, { key = 0, seq = 0, node = from, cost = 0 })
    -- Bound: one push per edge relaxation plus the start, so at most MAX_EDGES + 1 pops.
    while #heap > 0 do
        local entry = heapPop(heap)
        if entry.node == to then
            return via, entry.cost
        end
        if not done[entry.node] then
            done[entry.node] = true
            for _, edge in ipairs(graph.outgoing[entry.node]) do -- bound: edges out of one node
                local cost = entry.cost + edge.length
                if usable(edge, vehicle) and not done[edge.to] and (best[edge.to] == nil or cost < best[edge.to]) then
                    best[edge.to], via[edge.to], seq = cost, edge, seq + 1
                    heapPush(heap, { key = cost, seq = seq, node = edge.to, cost = cost })
                end
            end
        end
    end
    return nil
end

--- Plan the shortest route from node `from` to node `to` for a vehicle { width, height } in metres.
-- Returns a route { mapId, from, to, edges = { ids in order }, revisions = { [id] = revision }, length, width,
-- height }, or nil and the reason (unknown node, bad vehicle, no open edge sequence the vehicle fits, a length too
-- large for a double).
function RoadGraph.route(graph, from, to, vehicle)
    local problem = graphProblem(graph) or vehicleProblem(vehicle)
    if problem ~= nil then
        return nil, problem
    end
    if graph.nodes[from] == nil or graph.nodes[to] == nil then
        return nil, missingNode(graph, from, to)
    end
    local via, length = search(graph, from, to, vehicle)
    if via == nil then
        return nil, "no route from " .. from .. " to " .. to .. " for a vehicle " .. vehicle.width .. " m wide and " ..
            vehicle.height .. " m high"
    end
    if length == math.huge then
        return nil, "the shortest route from " .. from .. " to " .. to .. " is too long for a double"
    end
    local reversed, node = {}, to
    while node ~= from do -- bound: at most nodeCount edges, each node is reached once
        reversed[#reversed + 1] = via[node]
        node = via[node].from
    end
    local route = { mapId = graph.mapId, from = from, to = to, edges = {}, revisions = {}, length = length,
        width = vehicle.width, height = vehicle.height }
    for index = #reversed, 1, -1 do -- bound: edges of the route
        local edge = reversed[index]
        route.edges[#route.edges + 1] = edge.id
        route.revisions[edge.id] = edge.revision
    end
    return route
end

--- Check one edge of a route: present, unchanged since planning, open and fitting the vehicle; nil when it holds.
local function routeEdgeProblem(graph, route, id)
    local edge = graph.edges[id]
    if edge == nil then
        return "edge " .. shown(id) .. " of the route is not in the graph"
    end
    if edge.revision ~= route.revisions[id] then
        return "edge " .. id .. " changed since the route was planned (revision " .. edge.revision ..
            ", route has " .. shown(route.revisions[id]) .. ")"
    end
    if not usable(edge, route) then
        return "edge " .. id .. " is closed or does not fit the vehicle"
    end
    return nil
end

--- Check that a route's length is a finite number from zero up; nil when it is, else the reason.
local function lengthProblem(length)
    if type(length) ~= "number" or length ~= length or length < 0 or length == math.huge then
        return "route length must be a finite number from zero up"
    end
    return nil
end

--- Return nil for a dense, joined list of unchanged, usable edges from start to goal, or the first failure.
local function chainProblem(graph, route)
    local at, index = route.from, 0
    -- A list with n keys must hold every index from 1 to n. The # operator can hide keys after a hole.
    for _ in pairs(route.edges) do -- bound: one step per stored key, regardless of the largest index
        index = index + 1
        local id = route.edges[index]
        if id == nil then
            return "route edges must be a dense list"
        end
        local problem = routeEdgeProblem(graph, route, id)
        if problem ~= nil then
            return problem
        end
        if graph.edges[id].from ~= at then
            return "edge " .. id .. " does not start where the route stands (" .. at .. ")"
        end
        at = graph.edges[id].to
    end
    if at ~= route.to or graph.nodes[at] == nil then
        return "route does not end at " .. route.to
    end
    return nil
end

--- Check that a route still holds on the graph: same map, every edge present, at the revision it was planned with,
-- open and fitting the vehicle, and a dense list of edges joined end to end from `from` to `to`. Its `from` and `to`
-- must be node names and its length a finite number from zero up; that it is the sum of the edges is not checked.
-- Returns true, or nil and the reason naming the first edge that fails; a change to an edge the route does not use
-- never fails it.
function RoadGraph.checkRoute(graph, route)
    local problem = graphProblem(graph) or metatableProblem(route, "route")
    if problem ~= nil then
        return nil, problem
    end
    if type(route) ~= "table" or type(route.edges) ~= "table" or type(route.revisions) ~= "table" then
        return nil, "route must be a table with edges and revisions"
    end
    problem = metatableProblem(route.edges, "route edges") or metatableProblem(route.revisions, "route revisions")
    if problem ~= nil then
        return nil, problem
    end
    -- Checked before any comparison: comparing two tables can run an `__eq` of the caller's that raises.
    if not isText(route.from) or not isText(route.to) then
        return nil, "route from and to must be non-empty strings"
    end
    if route.mapId ~= graph.mapId then
        return nil, "route is for map " .. shown(route.mapId) .. ", the graph for map " .. graph.mapId
    end
    problem = vehicleProblem(route)
    if problem ~= nil then
        return nil, "route " .. problem
    end
    problem = lengthProblem(route.length) or chainProblem(graph, route)
    if problem ~= nil then
        return nil, problem
    end
    return true
end

--- Check that `metres` lies on the edge, from 0 to its length; nil when it does, else the reason.
local function metresProblem(edge, edgeId, metres)
    if type(metres) ~= "number" or metres ~= metres or metres < 0 or metres > edge.length then
        return "metres along edge " .. edgeId .. " must be from 0 to its length " .. edge.length
    end
    return nil
end

--- Measure a vehicle on a route from the edge it is on and the metres it has driven along that edge.
-- For a caller-supplied walk that repeats an edge, use its first occurrence.
-- Returns { onRoute = true, travelled = m, remaining = m } when the edge is on the route, { onRoute = false } when
-- the vehicle left it (a route deviation), or nil and the reason (a route `checkRoute` refuses, an edge id that is
-- not in the graph, metres outside the edge, or travel beyond the recorded route length).
function RoadGraph.progress(graph, route, edgeId, metres)
    local valid, problem = RoadGraph.checkRoute(graph, route)
    if not valid then
        return nil, problem
    end
    local edge, missing = liveEdge(graph, edgeId)
    if edge == nil then
        return nil, missing
    end
    problem = metresProblem(edge, edgeId, metres)
    if problem ~= nil then
        return nil, problem
    end
    local travelled = 0.0
    for index = 1, #route.edges do -- bound: edges of the route
        local id = route.edges[index]
        if id == edgeId then
            travelled = travelled + metres
            if travelled > route.length then
                return nil, "travelled metres exceed route length"
            end
            return { onRoute = true, travelled = travelled, remaining = route.length - travelled }
        end
        travelled = travelled + graph.edges[id].length
    end
    return { onRoute = false }
end

--- Plan again for a vehicle that stands `metres` along edge `edgeId` and still heads for `route.to`, after a road
-- change failed its route or after it left the route. The vehicle finishes the edge it is on, so the new route starts
-- with that edge and runs from its end to the goal by the shortest open road the vehicle fits; `progress` on the new
-- route then counts from the start of that edge. When the vehicle cannot go on by itself, the reason starts with
-- "manual guidance:" (issue 157: the job replans or falls back to manual guidance): the edge it stands on is
-- closed or no longer fits, no road leads from its end to the goal, or the route is too long for a double.
-- Returns the new route, or nil and the reason (also for an unknown edge, metres off the edge, a route of another
-- map or one without a goal or vehicle). The old route's edges, revisions and length are not read.
function RoadGraph.replan(graph, route, edgeId, metres)
    local problem = graphProblem(graph) or metatableProblem(route, "route")
    if problem ~= nil then
        return nil, problem
    end
    if type(route) ~= "table" or route.mapId ~= graph.mapId or graph.nodes[route.to] == nil then
        return nil, "route must be a route of map " .. graph.mapId .. " with a goal in the graph"
    end
    local edge, missing = liveEdge(graph, edgeId)
    if edge == nil then
        return nil, missing
    end
    problem = metresProblem(edge, edgeId, metres)
    if problem ~= nil then
        return nil, problem
    end
    local vehicle = { width = route.width, height = route.height }
    problem = vehicleProblem(vehicle)
    if problem ~= nil then
        return nil, "route " .. problem
    end
    if not usable(edge, vehicle) then
        return nil, "manual guidance: edge " .. edgeId .. " is closed or does not fit the vehicle"
    end
    local rest, reason = RoadGraph.route(graph, edge.to, route.to, vehicle)
    if rest == nil then
        return nil, "manual guidance: " .. reason
    end
    local fresh = { mapId = graph.mapId, from = edge.from, to = route.to, edges = { edgeId },
        revisions = { [edgeId] = edge.revision }, width = vehicle.width, height = vehicle.height }
    -- Summed edge by edge from the start, as `progress` does, so nothing remains at the goal.
    local length = edge.length
    for _, id in ipairs(rest.edges) do -- bound: edges of the rest of the route
        fresh.edges[#fresh.edges + 1] = id
        fresh.revisions[id] = rest.revisions[id]
        length = length + graph.edges[id].length
    end
    if length == math.huge then
        return nil, "manual guidance: the route from " .. edge.from .. " to " .. route.to .. " is too long for a double"
    end
    fresh.length = length
    return fresh
end

BullShiftRoadGraph = RoadGraph
return RoadGraph

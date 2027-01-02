-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Route guidance for a player driving by hand to a claimed job's source or destination (work package P06, issue 149).
--
-- Guidance only informs a human driver where the planned route goes. It never
-- steers, throttles, brakes, touches a vehicle or game global, or returns a
-- value for any vehicle control.
--
-- RoadGraph edges carry length, width and height without geometry. Caller road
-- geometry arrives as `shapes = { [edgeId] = { { east = <m>, north = <m> }, ... } }`,
-- starting at the edge's `from` end and ending at its `to` end. Node merging can
-- leave an edge's `length` in RoadGraph a few metres longer than the sum of its
-- shape pieces, so metres driven along an edge equal the driven share of the
-- shape times `edge.length`. `index` validates every edge's polyline once and
-- places its segments into a uniform square grid of `cell` metres so `locate`
-- inspects only nearby grid cells per frame instead of walking all edges.
--
-- `locate` finds the nearest open edge within `within` metres. When a route is
-- given, an open edge of that route within `within` wins over a non-route edge;
-- when a non-zero `heading = { east = <m>, north = <m> }` is given, an edge
-- pointing against the heading (dot product below zero) loses to one that does
-- not, distinguishing two opposite edges over one road and wrong-way driving.
-- On a two-way road the initial snap follows the heading, even when that means turning back at the road end.
-- Only `track` keeps the planned direction when the winning edge is its off-route reverse at the same point.
-- It reports the cosine against the route segment and resets the off-route timer. A separate opposite lane
-- or a road before the first retained edge can still trigger a replan after patience expires.
--
-- Map positions put east to the right and north up (`lua/bullshift/Units.lua`). With
-- east to the right and north up, a counter-clockwise turn is `"left"` and a
-- clockwise turn is `"right"`. Each turn angle is measured between the chord of
-- the last 10 m before a route node and the chord of the first 10 m after it:
-- below 30 degrees is `"straight"` and is not announced, 30 to 150 degrees is
-- `"left"` or `"right"`, and above 150 degrees is `"u_turn"`. Only nodes with
-- more than one outgoing edge in the graph are announced.
--
-- `start` locates the driver and plans to `goalNode`. `update` advances one step:
--   * Within `options.arrive` (default 15 m) straight-line distance of `goalNode`,
--     status becomes `"arrived"` and stays `"arrived"` across wobbles until `retarget`.
--   * When `RoadGraph.checkRoute` refuses the active route (an edge changed or
--     closed), `update` replans on the same step without waiting for `patience`.
--   * Staying within `options.leave` (default 30 m) of an open route edge that does
--     not lose to an opposite edge on `heading` reports `"driving"` with remaining
--     metres, the next announced turn and `ahead` points up to `options.view`
--     metres (default 150 m) along the route.
--   * Driving onto another open road within `options.within` (default 25 m) reports
--     `"off_route"` while off-route seconds stay below `options.patience` (default
--     3 s), then calls `RoadGraph.replan`; on refusal it reports `"no_route"` with
--     the reason, keeps the previous route, and resets the timer to try again after
--     `patience`.
--   * Outside `options.leave` of the route and outside `options.within` of every
--     open road, status is `"no_road"` with `back = { east, north, distance }` to
--     the nearest point on the route.
-- `retarget` plans to a new goal with the same options; `stop` marks guidance
-- `"stopped"` permanently so cancel and handback never restart by themselves.
--
-- Not known until the P01 game probe and the P06 road import (issues 144 and 154):
-- the game's east and north axes, their signs and metres per unit (`Units.frame`),
-- how vehicle heading is read in game coordinates, and the road splines, widths,
-- clearances and lane directions the game reports.
--
-- Every function returns a result or `nil` plus a reason and never raises. Any
-- table argument or nested record with a metatable (including `__metatable = false`)
-- is refused before reading a field. Caller numbers are converted to floats so Lua
-- 5.4 integers do not wrap. Load Units and RoadGraph first. RoadImport provides component labels for job plans.
-- In game, `source()` defines `BullShiftGuidance`, and `dofile` also returns the table.

local Units = BullShiftUnits or error("load lua/bullshift/Units.lua before lua/bullshift/Guidance.lua")
local RoadGraph = BullShiftRoadGraph or error("load lua/bullshift/RoadGraph.lua before lua/bullshift/Guidance.lua")

local Guidance = {}

--- RoadImport can add a distinct merged node at each end of its MAX_SAMPLES (4096) points.
Guidance.MAX_SHAPE_POINTS = 4098
--- Most grid cell-segment slots one spatial index may allocate.
Guidance.MAX_INDEX_CELLS = 262144
--- Default road snap radius in metres.
Guidance.DEFAULT_WITHIN = 25
--- Default distance off the route before it counts as left, in metres.
Guidance.DEFAULT_LEAVE = 30
--- Default seconds off the route before replanning.
Guidance.DEFAULT_PATIENCE = 3
--- Default arrival radius around the goal node, in metres.
Guidance.DEFAULT_ARRIVE = 15
--- Default lookahead distance along the route for `ahead`, in metres.
Guidance.DEFAULT_VIEW = 150
--- Metres sampled before and after a junction node to measure its turn angle.
Guidance.TURN_SAMPLE_METRES = 10
--- Turn angles strictly below this many degrees count as `"straight"` and are not announced.
Guidance.STRAIGHT_MAX_DEGREES = 30
--- Turn angles strictly above this many degrees count as `"u_turn"`.
Guidance.UTURN_MIN_DEGREES = 150

local INDEX = {}
local STATE = {}
local ORIGIN = { east = 0.0, north = 0.0 }
local MAX_WINDOW_CELLS = 4096
local TWIN_TOLERANCE_METRES = 1e-6 -- Allow rounding when the same segment is projected in reverse.
local NEAR_KEYS = { within = true, route = true, heading = true, visited = true }
local OPTION_KEYS = { within = true, leave = true, patience = true, arrive = true, view = true, heading = true }
local POSITIVE_OPTIONS = { "within", "leave", "arrive", "view" }
local atan2 = math.atan2 or math.atan

--- Report whether a value is a non-empty string.
local function isText(value)
    return type(value) == "string" and value ~= ""
end

--- Report whether a value is a finite number.
local function isFinite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

--- Report whether a value is a finite number above zero.
local function isPositive(value)
    return isFinite(value) and value > 0
end

--- Report whether a value is a finite number from zero up.
local function isNonNegative(value)
    return isFinite(value) and value >= 0
end

--- Refuse a table with a metatable without reading a field; nil for any other value.
local function metatableProblem(value, what)
    if type(value) == "table" and getmetatable(value) ~= nil then
        return what .. " must be a plain table without a metatable"
    end
    return nil
end

--- Format a caller value for a refusal reason without invoking table or userdata tostring.
local function shown(value)
    local kind = type(value)
    if kind == "table" or kind == "userdata" then
        return "a " .. kind
    end
    return tostring(value)
end

--- Check that `graph` is a plain RoadGraph made by `RoadGraph.new`; nil when valid, else the reason.
local function graphProblem(graph)
    local problem = metatableProblem(graph, "graph")
    if problem ~= nil then
        return problem
    end
    local _, edgeReason = RoadGraph.edge(graph, "")
    if edgeReason ~= nil and edgeReason ~= "no edge  in the graph" then
        return edgeReason
    end
    return nil
end

--- Check that `position` is a plain map position with finite east and north; nil when valid, else the reason.
local function positionProblem(position, what)
    local problem = metatableProblem(position, what)
    if problem ~= nil then
        return problem
    end
    if Units.distance(position, position) == nil then
        return what .. " must have finite east and north in metres"
    end
    return nil
end

--- Check that `vehicle` is a plain `{ width, height }` record with finite positive dimensions.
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

--- Normalize an optional heading `{ east, north }` into a unit vector, or return nil and the reason.
local function headingVector(heading)
    if heading == nil then
        return { east = 0.0, north = 0.0, active = false }
    end
    local problem = positionProblem(heading, "heading")
    if problem ~= nil then
        return nil, problem
    end
    local east, north = heading.east + 0.0, heading.north + 0.0
    local length, distReason = Units.distance(ORIGIN, { east = east, north = north })
    if length == nil then
        return nil, "heading: " .. distReason
    end
    if length == 0 then
        return { east = 0.0, north = 0.0, active = false }
    end
    return { east = east / length, north = north / length, active = true }
end

--- Validate and copy one edge's polyline shape `{ { east, north }, ... }`, precomputing cumulative lengths.
local function buildShape(id, raw)
    local problem = metatableProblem(raw, "shape for edge " .. id)
    if problem ~= nil then
        return nil, problem
    end
    if type(raw) ~= "table" or #raw < 2 then
        return nil, "shape for edge " .. id .. " must hold at least two map positions"
    end
    if #raw > Guidance.MAX_SHAPE_POINTS then
        return nil, "shape for edge " .. id .. " exceeds " .. Guidance.MAX_SHAPE_POINTS .. " points"
    end
    local points, segLengths, cumLengths = {}, {}, { 0.0 }
    for i = 1, #raw do -- bound: at most MAX_SHAPE_POINTS points
        problem = positionProblem(raw[i], "shape point " .. i .. " of edge " .. id)
        if problem ~= nil then
            return nil, problem
        end
        points[i] = { east = raw[i].east + 0.0, north = raw[i].north + 0.0 }
        if i > 1 then
            local seg, segReason = Units.distance(points[i - 1], points[i])
            if seg == nil then
                return nil, "shape for edge " .. id .. ": " .. segReason
            end
            segLengths[i - 1] = seg
            cumLengths[i] = cumLengths[i - 1] + seg
        end
    end
    local total = cumLengths[#points]
    if not isPositive(total) then
        return nil, "shape for edge " .. id .. " must have a finite positive length"
    end
    return { points = points, segLengths = segLengths, cumLengths = cumLengths, total = total }
end

--- Insert `id` once into cell `(cx, cy)` of `grid`, updating `counts` and global cell bounds.
local function markCell(grid, seen, cx, cy, id, counts)
    local seenRow = seen[cx]
    if seenRow == nil then
        seenRow = {}
        seen[cx] = seenRow
    end
    if seenRow[cy] then
        return
    end
    seenRow[cy] = true
    local row = grid[cx]
    if row == nil then
        row = {}
        grid[cx] = row
    end
    local bucket = row[cy]
    if bucket == nil then
        bucket = {}
        row[cy] = bucket
        counts.cells = counts.cells + 1
    end
    bucket[#bucket + 1] = id
    counts.minCx = counts.minCx == nil and cx or math.min(counts.minCx, cx)
    counts.maxCx = counts.maxCx == nil and cx or math.max(counts.maxCx, cx)
    counts.minCy = counts.minCy == nil and cy or math.min(counts.minCy, cy)
    counts.maxCy = counts.maxCy == nil and cy or math.max(counts.maxCy, cy)
end

--- Rasterize each segment bounding box of `shape` into `grid` within `MAX_INDEX_CELLS`.
local function insertShapeCells(grid, cell, id, shape, counts)
    local seen = {}
    for i = 1, #shape.points - 1 do -- bound: segments of one validated shape
        local a, b = shape.points[i], shape.points[i + 1]
        local cx0 = math.floor(math.min(a.east, b.east) / cell) + 0.0
        local cx1 = math.floor(math.max(a.east, b.east) / cell) + 0.0
        local cy0 = math.floor(math.min(a.north, b.north) / cell) + 0.0
        local cy1 = math.floor(math.max(a.north, b.north) / cell) + 0.0
        if not isFinite(cx0) or not isFinite(cx1) or not isFinite(cy0) or not isFinite(cy1) then
            return nil, "grid cell coordinates exceed a double for edge " .. id
        end
        local spanX, spanY = cx1 - cx0 + 1, cy1 - cy0 + 1
        if spanX > Guidance.MAX_INDEX_CELLS or spanY > Guidance.MAX_INDEX_CELLS
            or counts.entries + spanX * spanY > Guidance.MAX_INDEX_CELLS then
            return nil, "grid cell size is too small for the road shapes"
        end
        counts.entries = counts.entries + spanX * spanY
        for cx = cx0, cx1 do -- bound: spanX <= MAX_INDEX_CELLS
            for cy = cy0, cy1 do -- bound: spanY <= MAX_INDEX_CELLS
                markCell(grid, seen, cx, cy, id, counts)
            end
        end
    end
    return true
end

--- Return the edges of `graph` in their deterministic insertion order `1 .. graph.edgeCount`.
local function orderedEdges(graph)
    local list = {}
    for _, edge in pairs(graph.edges) do -- bound: graph.edgeCount edges
        list[edge.order] = edge
    end
    return list
end

--- Build a uniform spatial grid index of `cell` metres over `shapes` for `graph`.
-- Refuses a non-graph, metatables on `shapes` or any polyline/point, an edge id in `shapes` missing from `graph`
-- (naming the id), a graph edge missing from `shapes`, polylines with fewer than two points or non-positive length,
-- and a non-positive, non-finite or overly fine `cell` size. Returns the index table, or nil and the reason.
function Guidance.index(graph, shapes, cell)
    local problem = graphProblem(graph) or metatableProblem(shapes, "shapes")
    if problem ~= nil then
        return nil, problem
    end
    if type(shapes) ~= "table" then
        return nil, "shapes must be a plain table of edge polylines"
    end
    if not isPositive(cell) then
        return nil, "grid cell size must be a finite number above zero"
    end
    cell = cell + 0.0
    for edgeId in pairs(shapes) do -- bound: graph.edgeCount + 1; the first unknown edge returns
        if not isText(edgeId) or graph.edges[edgeId] == nil then
            return nil, "edge " .. shown(edgeId) .. " in shapes is not in the graph"
        end
    end
    local byId, edgeIds, grid = {}, {}, {}
    local counts = { entries = 0, cells = 0 }
    local ordered = orderedEdges(graph)
    for order = 1, graph.edgeCount do -- bound: graph.edgeCount edges
        local id = ordered[order].id
        if shapes[id] == nil then
            return nil, "missing shape for edge " .. id
        end
        local shape, shapeReason = buildShape(id, shapes[id])
        if shape == nil then
            return nil, shapeReason
        end
        local ok, cellReason = insertShapeCells(grid, cell, id, shape, counts)
        if not ok then
            return nil, cellReason
        end
        byId[id] = shape
        edgeIds[order] = id
    end
    -- Imported graphs already carry labels. Standalone Guidance can also track a plain graph without the importer.
    local labels = graph.componentOf
    if not labels and BullShiftRoadImport then
        local reason
        labels, reason = BullShiftRoadImport.components(graph)
        if not labels then return nil, reason end
    end
    return { [INDEX] = true, mapId = graph.mapId, cell = cell, shapes = byId, edgeIds = edgeIds, grid = grid,
        cellCount = counts.cells, minCx = counts.minCx, maxCx = counts.maxCx, minCy = counts.minCy,
        maxCy = counts.maxCy, componentOf = labels }
end

--- Check that `index` was built by `Guidance.index` for `graph.mapId`; nil when valid, else the reason.
local function indexProblem(index, graph)
    local problem = metatableProblem(index, "guidance index")
    if problem ~= nil then
        return problem
    end
    if type(index) ~= "table" or index[INDEX] ~= true then
        return "guidance index must be made by Guidance.index"
    end
    if index.mapId ~= graph.mapId then
        return "guidance index is for map " .. shown(index.mapId) .. ", the graph for map " .. graph.mapId
    end
    return nil
end

--- Project map position `pos` onto segment `a -> b` of length `segLen`.
local function projectSegment(pos, a, b, segLen)
    if segLen == 0 then
        local off = Units.distance(pos, a)
        return off, 0.0, a.east, a.north, 0.0, 0.0
    end
    local dx, dy = b.east - a.east, b.north - a.north
    local ux, uy = dx / segLen, dy / segLen
    local px, py = pos.east - a.east, pos.north - a.north
    if not isFinite(px) or not isFinite(py) then
        return nil
    end
    local proj = px * ux + py * uy
    local along, qEast, qNorth
    if proj <= 0 then
        along, qEast, qNorth = 0.0, a.east, a.north
    elseif proj >= segLen then
        along, qEast, qNorth = segLen, b.east, b.north
    else
        local ratio = proj / segLen
        along, qEast, qNorth = proj, a.east + dx * ratio, a.north + dy * ratio
    end
    local off = Units.distance(pos, { east = qEast, north = qNorth })
    return off, along, qEast, qNorth, ux, uy
end

--- Report whether a segment at `off` of length `segLen` improves on `(bestOff, bestZero)`.
local function betterSegment(off, segLen, bestOff, bestZero)
    if bestOff == nil or off < bestOff then
        return true
    end
    return off == bestOff and bestZero and segLen > 0
end

--- Project `pos` onto the closest segment of `shape`; return `{ off, share, driven, east, north, ux, uy }` or nil.
local function projectShape(pos, shape)
    local bestOff, bestDriven, bestEast, bestNorth, bestUx, bestUy, bestZero
    for i = 1, #shape.points - 1 do -- bound: segments of one shape
        local segLen = shape.segLengths[i]
        local off, along, qEast, qNorth, ux, uy = projectSegment(pos, shape.points[i], shape.points[i + 1], segLen)
        if off ~= nil and betterSegment(off, segLen, bestOff, bestZero) then
            bestOff, bestDriven = off, shape.cumLengths[i] + along
            bestEast, bestNorth, bestUx, bestUy = qEast, qNorth, ux, uy
            bestZero = (segLen == 0)
        end
    end
    if bestOff == nil then
        return nil
    end
    local share = math.min(1.0, math.max(0.0, bestDriven / shape.total))
    return { off = bestOff, share = share, driven = bestDriven, east = bestEast, north = bestNorth,
        ux = bestUx, uy = bestUy }
end

--- Validate `near.route` for `locate` and return a `{ [edgeId] = true }` lookup table, or nil and the reason.
local function locateRouteSet(graph, route)
    local problem = metatableProblem(route, "route")
    if problem ~= nil then
        return nil, problem
    end
    if type(route) ~= "table" or type(route.edges) ~= "table" then
        return nil, "route must be a plain table with edges"
    end
    problem = metatableProblem(route.edges, "route edges")
    if problem ~= nil then
        return nil, problem
    end
    if route.mapId ~= nil and (not isText(route.mapId) or route.mapId ~= graph.mapId) then
        return nil, "route is for map " .. shown(route.mapId) .. ", the graph for map " .. graph.mapId
    end
    if #route.edges > RoadGraph.MAX_EDGES then
        return nil, "route exceeds " .. RoadGraph.MAX_EDGES .. " edges"
    end
    local set = {}
    for i = 1, #route.edges do -- bound: at most RoadGraph.MAX_EDGES edges
        local id = route.edges[i]
        if not isText(id) then
            return nil, "route edge id must be a non-empty string"
        end
        set[id] = true
    end
    return set
end

--- Validate `near` (either a positive radius in metres or `{ within, route, heading, visited }`).
local function parseNear(graph, near)
    if type(near) == "number" then
        if not isPositive(near) then
            return nil, "near distance must be a finite number above zero"
        end
        return { within = near + 0.0, routeSet = {}, heading = { east = 0.0, north = 0.0, active = false } }
    end
    local problem = metatableProblem(near, "near")
    if problem ~= nil then
        return nil, problem
    end
    if type(near) ~= "table" then
        return nil, "near must be a positive distance in metres or a plain table"
    end
    for key in pairs(near) do -- bound: four allowed fields; the first other key returns
        if not NEAR_KEYS[key] then
            return nil, "near may name within, route, heading and visited only, not " .. shown(key)
        end
    end
    if not isPositive(near.within) then
        return nil, "near.within must be a finite number above zero"
    end
    local routeSet = {}
    if near.route ~= nil then
        local setReason
        routeSet, setReason = locateRouteSet(graph, near.route)
        if routeSet == nil then
            return nil, setReason
        end
    end
    local heading, headReason = headingVector(near.heading)
    if heading == nil then
        return nil, headReason
    end
    if near.visited ~= nil then
        problem = metatableProblem(near.visited, "near.visited")
        if problem ~= nil or type(near.visited) ~= "table" then
            return nil, problem or "near.visited must be a plain table"
        end
    end
    return { within = near.within + 0.0, routeSet = routeSet, heading = heading, visited = near.visited }
end

--- Compute the clamped grid cell window overlapping `[pos - within, pos + within]`, or nil when disjoint.
local function clampWindow(index, pos, within)
    if index.cellCount == 0 then
        return nil
    end
    local minEast, maxEast = pos.east - within, pos.east + within
    local minNorth, maxNorth = pos.north - within, pos.north + within
    local qx0 = isFinite(minEast) and (math.floor(minEast / index.cell) + 0.0) or index.minCx
    local qx1 = isFinite(maxEast) and (math.floor(maxEast / index.cell) + 0.0) or index.maxCx
    local qy0 = isFinite(minNorth) and (math.floor(minNorth / index.cell) + 0.0) or index.minCy
    local qy1 = isFinite(maxNorth) and (math.floor(maxNorth / index.cell) + 0.0) or index.maxCy
    if qx1 < index.minCx or qx0 > index.maxCx or qy1 < index.minCy or qy0 > index.maxCy then
        return nil
    end
    return {
        qx0 = math.max(qx0, index.minCx),
        qx1 = math.min(qx1, index.maxCx),
        qy0 = math.max(qy0, index.minCy),
        qy1 = math.min(qy1, index.maxCy),
    }
end

--- Collect unique candidate edge ids from grid cells near `pos`, returning `candidates, visitedCells`.
local function candidateEdges(index, pos, within)
    local window = clampWindow(index, pos, within)
    if window == nil then
        return {}, 0
    end
    local span = (window.qx1 - window.qx0 + 1) * (window.qy1 - window.qy0 + 1)
    if span > MAX_WINDOW_CELLS then
        return index.edgeIds, index.cellCount
    end
    local candidates, seen, visitedCells = {}, {}, 0
    for cx = window.qx0, window.qx1 do -- bound: window width <= MAX_WINDOW_CELLS
        local row = index.grid[cx]
        for cy = window.qy0, window.qy1 do -- bound: total (cx, cy) pairs <= MAX_WINDOW_CELLS
            visitedCells = visitedCells + 1
            local bucket = row and row[cy]
            if bucket ~= nil then
                for i = 1, #bucket do -- bound: edges in one cell
                    local id = bucket[i]
                    if not seen[id] then
                        seen[id] = true
                        candidates[#candidates + 1] = id
                    end
                end
            end
        end
    end
    return candidates, visitedCells
end

--- Report whether candidate `a` beats `b` by heading, route membership, distance, alignment and order.
local function betterCandidate(a, b)
    if a.against ~= b.against then
        return not a.against
    end
    if a.onRoute ~= b.onRoute then
        return a.onRoute
    end
    if a.off ~= b.off then
        return a.off < b.off
    end
    if a.cosAngle ~= b.cosAngle then
        return a.cosAngle > b.cosAngle
    end
    return a.order < b.order
end

--- Evaluate one candidate open edge against `pos` and `spec`; return the scored entry or nil.
local function scoreCandidate(id, edge, shape, pos, spec)
    if edge == nil or shape == nil or edge.closed then
        return nil
    end
    local proj = projectShape(pos, shape)
    if proj == nil or proj.off > spec.within then
        return nil
    end
    local scaled = proj.share * edge.length
    local metres = math.min(edge.length, math.max(0.0, scaled))
    local cosAngle = 0.0
    if spec.heading.active then
        cosAngle = proj.ux * spec.heading.east + proj.uy * spec.heading.north
    end
    return {
        edge = id,
        metres = metres,
        off = proj.off,
        east = proj.east,
        north = proj.north,
        against = (cosAngle < 0.0),
        onRoute = (spec.routeSet[id] == true),
        cosAngle = cosAngle,
        order = edge.order,
    }
end

--- Opposite lanes can share both junctions without sharing the driver's projection.
local function reverseTwin(graph, best, hit)
    local edge, other = graph.edges[best.edge], graph.edges[hit.edge]
    return edge.from == other.to and edge.to == other.from
        and math.abs(best.off - hit.off) <= TWIN_TOLERANCE_METRES
        and (Units.distance(best, hit) or math.huge) <= TWIN_TOLERANCE_METRES
end

--- Keep the heading winner on a planned U-turn. For repeated matches prefer the next traversal.
local function trackedHit(graph, route, best, routeHits, current)
    local first
    for i = 1, #route.edges do -- bound: validated route edges, using only hits already scored in the window
        local hit = routeHits[route.edges[i]]
        local tied = hit and best.cosAngle == 0 and hit.cosAngle == 0
        if hit and (hit == best or ((not best.onRoute or tied) and reverseTwin(graph, best, hit))) then
            hit.firstIndex = hit.firstIndex or i
            if i >= current then
                hit.routeIndex = i
                return hit
            end
            first = first or hit
        end
    end
    if first then first.routeIndex = first.firstIndex end
    return first
end

--- Share projection and ranking between a single snap, a fixed goal and the per-component plan search.
local function locate(graph, index, position, near, goalNode, grouped, trackFrom)
    local problem = graphProblem(graph) or indexProblem(index, graph) or positionProblem(position, "map position")
    if problem ~= nil then
        return nil, problem
    end
    local spec, nearReason = parseNear(graph, near)
    if spec == nil then
        return nil, nearReason
    end
    local pos = { east = position.east + 0.0, north = position.north + 0.0 }
    local candidates, visitedCells = candidateEdges(index, pos, spec.within)
    if spec.visited ~= nil then
        spec.visited.cells = visitedCells
        spec.visited.edges = #candidates
    end
    local best, hits = nil, grouped and {} or nil
    local routeHits = trackFrom and spec.heading.active and {} or nil
    local labels = (grouped or goalNode) and index.componentOf
    local wanted = labels and labels[goalNode]
    for i = 1, #candidates do -- bound: unique candidate edges in the search window
        local id = candidates[i]
        local edge = graph.edges[id]
        local component = labels and edge and labels[edge.from] or 1
        if not wanted or component == wanted then
            local entry = scoreCandidate(id, edge, index.shapes[id], pos, spec)
            if routeHits and entry and entry.onRoute then routeHits[id] = entry end
            local previous = best
            if hits then previous = hits[component] end
            if entry and (not previous or betterCandidate(entry, previous)) then
                best = entry
                if hits then hits[component] = entry end
            end
        end
    end
    if best == nil then
        return nil, "no road within " .. string.format("%g", spec.within) .. " m"
    end
    if routeHits then return trackedHit(graph, near.route, best, routeHits, trackFrom) end
    return hits or { edge = best.edge, metres = best.metres, off = best.off,
        cosAngle = goalNode and spec.heading.active and best.cosAngle or nil }
end

--- Find the nearest open edge to `position` within `near` (`within` metres or `{ within, route, heading, visited }`).
-- Prefers an open edge not pointing against `heading` over one pointing against it, then an edge on `near.route`
-- over another edge within `within`, then the smallest distance `off` from the road. Scales `metres` along the edge
-- by `edge.length`. When `near.visited` is a plain table, writes `cells` and `edges` inspection counts into it.
-- Returns `{ edge = id, metres = m, off = m }`, or nil and `"no road within ..."` (or an input validation reason).
function Guidance.locate(graph, index, position, near)
    return locate(graph, index, position, near)
end

--- Return the best open road hit per weak component, including the projected east and north coordinates.
function Guidance.byComponent(graph, index, position, near)
    return locate(graph, index, position, near, nil, true)
end

--- Interpolate the map position at `target` metres (`0 .. shape.total`) along `shape`.
local function pointAtShapeMetres(shape, target)
    if target <= 0 then
        local first = shape.points[1]
        return { east = first.east, north = first.north }
    end
    for i = 1, #shape.points - 1 do -- bound: segments of one shape
        local segEnd = shape.cumLengths[i + 1]
        if target <= segEnd then
            local segLen = shape.segLengths[i]
            local a, b = shape.points[i], shape.points[i + 1]
            if segLen == 0 then
                return { east = b.east, north = b.north }
            end
            local frac = (target - shape.cumLengths[i]) / segLen
            return { east = a.east + (b.east - a.east) * frac, north = a.north + (b.north - a.north) * frac }
        end
    end
    local last = shape.points[#shape.points]
    return { east = last.east, north = last.north }
end

--- Compute the 10 m approach or departure chord vector of `shape` near a junction node.
local function chordVector(shape, incoming)
    local pStart, pEnd
    if incoming then
        pStart = pointAtShapeMetres(shape, math.max(0.0, shape.total - Guidance.TURN_SAMPLE_METRES))
        pEnd = shape.points[#shape.points]
    else
        pStart = shape.points[1]
        pEnd = pointAtShapeMetres(shape, math.min(shape.total, Guidance.TURN_SAMPLE_METRES))
    end
    local dEast, dNorth = pEnd.east - pStart.east, pEnd.north - pStart.north
    if dEast == 0 and dNorth == 0 then
        local first, last = shape.points[1], shape.points[#shape.points]
        dEast = (last.east - first.east) / shape.total
        dNorth = (last.north - first.north) / shape.total
    end
    return dEast, dNorth
end

--- Classify the turn between `inShape` and `outShape`: `"straight"`, `"left"`, `"right"` or `"u_turn"`.
local function turnKind(inShape, outShape)
    local inEast, inNorth = chordVector(inShape, true)
    local outEast, outNorth = chordVector(outShape, false)
    local dot = inEast * outEast + inNorth * outNorth
    local cross = inEast * outNorth - inNorth * outEast
    local degrees = math.deg(atan2(math.abs(cross), dot))
    if degrees < Guidance.STRAIGHT_MAX_DEGREES then
        return "straight"
    end
    if degrees > Guidance.UTURN_MIN_DEGREES then
        return "u_turn"
    end
    if cross >= 0 then
        return "left"
    end
    return "right"
end

--- Find the next announced turn along `route` from `(edgeIndex, metres)`, or nil when none remains.
local function nextTurn(graph, index, route, edgeIndex, metres)
    local distance = 0.0
    for j = edgeIndex, #route.edges - 1 do -- bound: remaining transitions on the route
        local edge = graph.edges[route.edges[j]]
        if j == edgeIndex then
            distance = distance + math.max(0.0, edge.length - metres)
        else
            distance = distance + edge.length
        end
        local nodeId = edge.to
        local outgoing = graph.outgoing[nodeId]
        if outgoing ~= nil and #outgoing > 1 then
            local kind = turnKind(index.shapes[edge.id], index.shapes[route.edges[j + 1]])
            if kind ~= "straight" then
                local pt = graph.nodes[nodeId]
                return { turn = kind, distance = distance, point = { east = pt.east, north = pt.north } }
            end
        end
    end
    return nil
end

--- Append `{ east, north }` to `points` unless it duplicates the previous point.
local function appendPoint(points, east, north)
    local last = points[#points]
    if last == nil or last.east ~= east or last.north ~= north then
        points[#points + 1] = { east = east, north = north }
    end
end

--- Append lookahead points along one route edge starting at `startMetres`, returning the remaining view budget.
local function aheadEdge(points, shape, edgeLength, startMetres, budget)
    local startShare = edgeLength > 0 and math.min(1.0, math.max(0.0, startMetres / edgeLength)) or 0.0
    local startShape = startShare * shape.total
    local origin = pointAtShapeMetres(shape, startShape)
    appendPoint(points, origin.east, origin.north)
    local scale = edgeLength / shape.total
    for i = 1, #shape.points - 1 do -- bound: segments of one shape
        local segEnd = shape.cumLengths[i + 1]
        if segEnd > startShape and budget > 0 then
            local segStart = math.max(shape.cumLengths[i], startShape)
            local a = segStart > shape.cumLengths[i] and origin or shape.points[i]
            local b = shape.points[i + 1]
            local pieceRoute = (segEnd - segStart) * scale
            if pieceRoute <= budget then
                appendPoint(points, b.east, b.north)
                budget = budget - pieceRoute
            else
                local frac = budget / pieceRoute
                appendPoint(points, a.east + (b.east - a.east) * frac, a.north + (b.north - a.north) * frac)
                return 0.0
            end
        end
    end
    return budget
end

--- Build the list of route polyline points up to `view` metres ahead of `(edgeIndex, metres)`.
local function aheadPoints(graph, index, route, edgeIndex, metres, view)
    if #route.edges == 0 then
        local goal = graph.nodes[route.to]
        return { { east = goal.east, north = goal.north } }
    end
    local points, budget = {}, view
    for j = edgeIndex, #route.edges do -- bound: remaining edges of the route
        local id = route.edges[j]
        local startMetres = j == edgeIndex and metres or 0.0
        budget = aheadEdge(points, index.shapes[id], graph.edges[id].length, startMetres, budget)
        if budget <= 0 then
            break
        end
    end
    return points
end

--- Find the nearest point on `route` to `pos`, returning `back = { east, north, distance }, remaining` or nil, reason.
local function nearestRoutePoint(graph, index, route, pos)
    if #route.edges == 0 then
        local goal = graph.nodes[route.to]
        local dist, reason = Units.distance(pos, goal)
        if dist == nil then
            return nil, reason
        end
        return { east = goal.east, north = goal.north, distance = dist }, 0.0
    end
    local best, bestRemaining
    local travelled = 0.0
    for j = 1, #route.edges do -- bound: edges of the route
        local id = route.edges[j]
        local shape = index.shapes[id]
        local edge = graph.edges[id]
        local edgeLen = edge ~= nil and edge.length or (shape and shape.total or 0.0)
        if shape ~= nil then
            local proj = projectShape(pos, shape)
            if proj ~= nil and (best == nil or proj.off < best.distance) then
                best = { east = proj.east, north = proj.north, distance = proj.off }
                bestRemaining = math.max(0.0, route.length - (travelled + proj.share * edgeLen))
            end
        end
        travelled = travelled + edgeLen
    end
    if best == nil then
        return nil, "the distance between the map positions is too large for a double"
    end
    return best, bestRemaining
end

--- Return the 1-based position of `edgeId` in `route.edges`, or nil when `edgeId` is not on `route`.
local function routeEdgeIndex(route, edgeId)
    for i = 1, #route.edges do -- bound: edges of the route
        if route.edges[i] == edgeId then
            return i
        end
    end
    return nil
end

--- Validate optional guidance `options` (`within`, `leave`, `patience`, `arrive`, `view`, `heading`) and fill defaults.
local function parseOptions(options)
    local parsed = {
        within = Guidance.DEFAULT_WITHIN + 0.0,
        leave = Guidance.DEFAULT_LEAVE + 0.0,
        patience = Guidance.DEFAULT_PATIENCE + 0.0,
        arrive = Guidance.DEFAULT_ARRIVE + 0.0,
        view = Guidance.DEFAULT_VIEW + 0.0,
    }
    if options == nil then
        return parsed
    end
    local problem = metatableProblem(options, "options")
    if problem ~= nil or type(options) ~= "table" then
        return nil, problem or "options must be a plain table"
    end
    for key in pairs(options) do -- bound: six allowed fields; the first other key returns
        if not OPTION_KEYS[key] then
            return nil, "unknown guidance option " .. shown(key)
        end
    end
    for _, field in ipairs(POSITIVE_OPTIONS) do -- bound: four positive distance options
        if options[field] ~= nil then
            if not isPositive(options[field]) then
                return nil, "options." .. field .. " must be a finite number above zero"
            end
            parsed[field] = options[field] + 0.0
        end
    end
    if options.patience ~= nil then
        if not isNonNegative(options.patience) then
            return nil, "options.patience must be a finite number from zero up"
        end
        parsed.patience = options.patience + 0.0
    end
    if options.heading ~= nil then
        local heading, headReason = headingVector(options.heading)
        if heading == nil then
            return nil, headReason
        end
        parsed.heading = { east = options.heading.east + 0.0, north = options.heading.north + 0.0 }
    end
    return parsed
end

--- Plan a route to `goalNode` for `vehicle` from the located road `hit = { edge, metres }`.
local function planFromHit(graph, hit, goalNode, vehicle)
    local edge = graph.edges[hit.edge]
    if hit.metres >= edge.length and edge.to ~= goalNode then
        local fromEnd = RoadGraph.route(graph, edge.to, goalNode, vehicle)
        if fromEnd ~= nil then
            return fromEnd
        end
    end
    local stub = { mapId = graph.mapId, to = goalNode, width = vehicle.width, height = vehicle.height }
    local planned, reason = RoadGraph.replan(graph, stub, hit.edge, hit.metres)
    if planned ~= nil then
        return planned
    end
    if hit.metres <= 0 then
        local fromStart = RoadGraph.route(graph, edge.from, goalNode, vehicle)
        if fromStart ~= nil then
            return fromStart
        end
    end
    return nil, reason
end

--- Check that `state` is an untampered guidance state plain table made by `Guidance.start`.
local function stateProblem(state)
    local problem = metatableProblem(state, "guidance state")
    if problem ~= nil then
        return problem
    end
    if type(state) ~= "table" or state[STATE] ~= true then
        return "guidance state must be made by Guidance.start"
    end
    return graphProblem(state.graph) or indexProblem(state.index, state.graph)
end

--- Locate the player within `options.within` and plan a route to `goalNode` for `vehicle`.
-- `options` may set `within` (default 25 m), `leave` (default 30 m), `patience` (default 3 s), `arrive` (default
-- 15 m), `view` (default 150 m) and `heading` (`{ east, north }` for the initial road snap).
-- Returns a plain guidance state table, or nil and the reason.
function Guidance.start(graph, index, position, goalNode, vehicle, options)
    local problem = graphProblem(graph) or indexProblem(index, graph)
        or positionProblem(position, "map position") or vehicleProblem(vehicle)
    if problem ~= nil then
        return nil, problem
    end
    if not isText(goalNode) or graph.nodes[goalNode] == nil then
        return nil, "node " .. shown(goalNode) .. " is not in the graph"
    end
    local opts, optReason = parseOptions(options)
    if opts == nil then
        return nil, optReason
    end
    local hit, locateReason = locate(graph, index, position,
        { within = opts.within, heading = opts.heading }, goalNode)
    if hit == nil then
        return nil, locateReason
    end
    local cleanVehicle = { width = vehicle.width + 0.0, height = vehicle.height + 0.0 }
    local route, planReason = planFromHit(graph, hit, goalNode, cleanVehicle)
    if route == nil then
        return nil, planReason
    end
    return {
        [STATE] = true,
        graph = graph,
        index = index,
        goalNode = goalNode,
        vehicle = cleanVehicle,
        options = opts,
        route = route,
        offSeconds = 0.0,
        arrived = false,
        stopped = false,
    }
end

--- Build the `"driving"` report for `hit` on `state.route`.
local function drivingReport(state, hit, replanned, edgeIndex)
    local prog, progReason = RoadGraph.progress(state.graph, state.route, hit.edge, hit.metres)
    if prog == nil then
        return nil, progReason
    end
    edgeIndex = edgeIndex or routeEdgeIndex(state.route, hit.edge)
    local remaining = math.max(0.0, prog.remaining)
    -- RoadGraph.progress measures from the first occurrence of an edge in a walk.
    for i = hit.firstIndex or edgeIndex, edgeIndex - 1 do -- bound: edges before the selected occurrence
        remaining = math.max(0.0, remaining - state.graph.edges[state.route.edges[i]].length)
    end
    return {
        status = "driving",
        remaining = remaining,
        next = nextTurn(state.graph, state.index, state.route, edgeIndex, hit.metres),
        ahead = aheadPoints(state.graph, state.index, state.route, edgeIndex, hit.metres, state.options.view),
        replanned = replanned,
    }
end

--- Handle an update step where `RoadGraph.checkRoute` refused `state.route`: replan immediately on the same step.
local function replanBrokenRoute(state, pos, heading)
    local hit, locateReason = locate(state.graph, state.index, pos,
        { route = state.route, within = state.options.leave, heading = heading }, state.goalNode)
    if hit == nil or routeEdgeIndex(state.route, hit.edge) == nil then
        hit, locateReason = locate(state.graph, state.index, pos,
            { within = state.options.within, heading = heading }, state.goalNode)
    end
    if hit == nil then
        local back, rem = nearestRoutePoint(state.graph, state.index, state.route, pos)
        if back == nil then
            return nil, rem
        end
        return { status = "no_road", remaining = rem, next = nil, ahead = {}, back = back,
            replanned = false, reason = locateReason }
    end
    local fresh, replanReason = RoadGraph.replan(state.graph, state.route, hit.edge, hit.metres)
    state.offSeconds = 0.0
    if fresh == nil then
        local back, rem = nearestRoutePoint(state.graph, state.index, state.route, pos)
        if back == nil then
            return nil, rem
        end
        return { status = "no_route", remaining = rem, next = nil, ahead = {},
            replanned = false, reason = replanReason }
    end
    state.route, state.routeIndex = fresh, nil
    return drivingReport(state, hit, true)
end

--- Handle an update step where the driver is outside `options.leave` of `state.route` or facing against it.
local function offRouteStep(state, pos, heading, seconds, world)
    local network = world or state
    local hit, locateReason = locate(network.graph, network.index, pos,
        { within = state.options.within, heading = heading }, not world and state.goalNode or nil)
    local back, rem = nearestRoutePoint(state.graph, state.index, state.route, pos)
    if back == nil then
        return nil, rem
    end
    if hit == nil then
        return { status = "no_road", remaining = rem, next = nil, ahead = {}, back = back,
            replanned = false, reason = locateReason }
    end
    state.offSeconds = state.offSeconds + seconds
    if state.offSeconds < state.options.patience then
        return { status = "off_route", remaining = rem, next = nil, ahead = {}, replanned = false }
    end
    state.offSeconds = 0.0
    if world then
        return { status = "replan" }
    end
    local fresh, replanReason = RoadGraph.replan(state.graph, state.route, hit.edge, hit.metres)
    if fresh == nil then
        return { status = "no_route", remaining = rem, next = nil, ahead = {},
            replanned = false, reason = replanReason }
    end
    state.route, state.routeIndex = fresh, nil
    return drivingReport(state, hit, true)
end

--- Run one active (non-stopped, non-arrived) guidance step at validated `pos`.
local function activeStep(state, pos, heading, seconds, world)
    local goalDist, distReason = Units.distance(pos, state.graph.nodes[state.goalNode])
    if goalDist == nil then
        return nil, distReason
    end
    if goalDist <= state.options.arrive then
        state.arrived = true
        state.offSeconds = 0.0
        return { status = "arrived", remaining = 0.0, next = nil, ahead = {}, replanned = false }
    end
    if not RoadGraph.checkRoute(state.graph, state.route) then
        if world then return { status = "replan" } end
        return replanBrokenRoute(state, pos, heading)
    end
    if #state.route.edges == 0 and goalDist <= state.options.leave then
        state.offSeconds = 0.0
        local goal = state.graph.nodes[state.goalNode]
        return { status = "driving", remaining = 0.0, next = nil,
            ahead = { { east = goal.east, north = goal.north } }, replanned = false }
    end
    local routeHit = locate(state.graph, state.index, pos,
        { route = state.route, within = state.options.leave, heading = heading }, state.goalNode,
        false, world and (state.routeIndex or 1))
    local edgeIndex = routeHit and (routeHit.routeIndex or routeEdgeIndex(state.route, routeHit.edge))
    if edgeIndex then
        state.offSeconds = 0.0
        local report, reason = drivingReport(state, routeHit, false, edgeIndex)
        if world and report then
            state.routeIndex = edgeIndex
            report.routeIndex, report.cosAngle = edgeIndex, routeHit.cosAngle
        end
        return report, reason
    end
    return offRouteStep(state, pos, heading, seconds, world)
end

local function update(state, position, heading, seconds, world)
    local problem = stateProblem(state) or positionProblem(position, "map position")
    if problem ~= nil then
        return nil, problem
    end
    local _, headReason = headingVector(heading)
    if headReason ~= nil then
        return nil, headReason
    end
    if not isNonNegative(seconds) then
        return nil, "elapsed seconds must be a finite number from zero up"
    end
    seconds = seconds + 0.0
    if state.stopped then
        return { status = "stopped", remaining = 0.0, next = nil, ahead = {}, replanned = false }
    end
    if state.arrived then
        return { status = "arrived", remaining = 0.0, next = nil, ahead = {}, replanned = false }
    end
    local pos = { east = position.east + 0.0, north = position.north + 0.0 }
    return activeStep(state, pos, heading, seconds, world)
end

--- Advance guidance by `seconds` at `position` and optional `heading`.
-- Returns `{ status, remaining, next, ahead, replanned, reason, back }`, or nil and the reason for invalid inputs.
-- Statuses: `"driving"`, `"off_route"`, `"arrived"`, `"no_road"`, `"no_route"` and `"stopped"`.
function Guidance.update(state, position, heading, seconds)
    return update(state, position, heading, seconds)
end

--- Track the active edge in `routeIndex`. Report "replan" when JobDrive must choose both ends on `world`.
function Guidance.track(state, position, heading, seconds, world)
    if type(world) ~= "table" or getmetatable(world) ~= nil then
        return nil, "world must be a plain table"
    end
    local problem = graphProblem(world.graph) or indexProblem(world.index, world.graph)
    if problem then return nil, problem end
    return update(state, position, heading, seconds, world)
end

--- Switch an active guidance state to a new `goalNode` (such as from source to destination) with the same options.
-- Refuses a stopped state, bad position, unknown goal node, or unroutable position without changing `state`.
-- Updates `state` in place, clears `arrived` and `offSeconds`, and returns `state`, or nil and the reason.
function Guidance.retarget(state, position, goalNode)
    local problem = stateProblem(state) or positionProblem(position, "map position")
    if problem ~= nil then
        return nil, problem
    end
    if not isText(goalNode) or state.graph.nodes[goalNode] == nil then
        return nil, "node " .. shown(goalNode) .. " is not in the graph"
    end
    if state.stopped then
        return nil, "guidance is stopped"
    end
    local hit, locateReason = locate(state.graph, state.index, position,
        { within = state.options.within }, goalNode)
    if hit == nil then
        return nil, locateReason
    end
    local route, planReason = planFromHit(state.graph, hit, goalNode, state.vehicle)
    if route == nil then
        return nil, planReason
    end
    state.goalNode = goalNode
    state.route = route
    state.routeIndex = nil
    state.offSeconds = 0.0
    state.arrived = false
    return state
end

--- Stop `state` permanently so any later `update` reports `"stopped"` and `retarget` refuses.
-- Returns `true`, or nil and the reason when `state` is not a guidance state.
function Guidance.stop(state)
    local problem = stateProblem(state)
    if problem ~= nil then
        return nil, problem
    end
    state.stopped = true
    return true
end

BullShiftGuidance = Guidance
return Guidance

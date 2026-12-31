-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Import game road splines into a BullShiftRoadGraph, detect edits and compare routes (work package P06, issues 154, 157).
--
-- `fingerprint` builds an order-independent digest of `splines` using at most seven engine calls per spline
-- (`getSplineLength`, `getIsSplineClosed`, `getUserAttribute` for both clearances and `getSplinePosition`
-- at `t = 0`, `0.5` and `1`). It shares the metadata checks and `MAX_ROADS` bound with `read` and marks
-- missing clearances separately from explicit values. Edits between the three positions can go unnoticed.
--
-- `read` samples the road spline table from the mission's AI system through an engine adapter table
-- `{ getSplineLength, getSplinePosition, getIsSplineClosed, getUserAttribute }`, calling every engine function
-- under `pcall`. Because the game walks its spline table with `for spline in pairs(splines)` in one place and as a
-- list in another, `read` accepts both shapes: each entry's spline entity id is its numeric value when the value is
-- a number, or its numeric key when the value is not a number. `t` in `getSplinePosition(id, t)` runs from `0` to
-- `1` and is not in metres, so `read` chooses at least `2` samples (`3` on a closed spline so an interior point is
-- visited) with a length step of at most `defaults.step` (default `5` game units). `"maxWidth"` and `"maxHeight"`
-- user attributes may be numbers, numeric text or `nil` (falling back to `defaults.width` and `defaults.height` from
-- the AI system). A spline with a non-finite id, length or sampled coordinate, a length `<= 0`, or a width or height
-- attribute that is not a positive finite number is skipped and reported in `{ skipped = { { index, reason }, ... } }`
-- ordered by input key. Input counts above `MAX_ROADS` or per-spline sample counts above `MAX_SAMPLES` are refused
-- naming the cap, never cut in silence. Kept splines are sorted by first sampled point (`x`, then `z`, then `y`),
-- then `length` (breaking remaining ties by subsequent points and attributes, never by entity id, which can differ
-- between two loads of one map) and numbered `"spline-1"`, `"spline-2"`, ...
--
-- `build` turns that road list into a `BullShiftRoadGraph` for `mapId`, converting horizontal `(x, z)` through
-- `options.frame` (`Units.toMap`) and vertical `y` by `frame.metresPerUnit` into metres. `options.direction` must be
-- `"forward"` or `"both"` and has no default. Road ends within `options.join` metres horizontally (default `2`) and
-- `options.rise` metres in height (default `2`) of a node's first member merge into the nearest such node. Merging
-- never chains. An open road's end near the interior of another road splits it there (T junction) unless it is
-- already near one of its ends. The same limits apply to an end meeting its own road, but only interior points
-- more than `join` metres away along the road qualify. The nearest qualifying projection wins, so a tight hairpin
-- can form a junction too. Only matched end indices are sorted and visited when collecting the splits.
-- Ends near each other on the same road keep the loop rule below.
-- Two roads that only cross without an end nearby, or pass over each other with a height difference above
-- `rise`, get no node. Closed splines (and open loops whose ends merge while an interior point lies outside the node)
-- are split at an interior sample into at least two edges because `RoadGraph.addEdge` refuses an edge from a node to
-- itself; a closed spline wholly inside one join neighbourhood is left out of the graph and listed in `skipped`,
-- while an open stub whose points all lie inside one merged node adds no self-edge. If both ends of a piece merge
-- into one node, its farthest interior sample outside that node's join or rise limit splits the piece in two.
-- This split has not been tried in the game. Near searches index ends and nodes in spatial grids of cell size `join`
-- instead of scanning all pairs. Each edge takes its road's width and height, and its length is the horizontal sum of
-- its sampled pieces plus the straight distances from the merged `from` and `to` nodes to the piece's own ends (never
-- below the straight line between the merged nodes). Split roads number their edges `"<id>/1"`, `"<id>/2"`, ..., and
-- `"both"` adds reverse edges with suffix `"/back"`. `build` returns the graph and `{ nodes, edges, joins,
-- components, isolated, shapes, gaps, skipped }`. `joins` counts endpoint merges into existing nodes, `components`
-- counts weakly connected parts by an iterative walk, and `isolated` counts roads that share no node with any other
-- road. `graph.componentOf[nodeId]` retains the component numbers before any closures.
-- `shapes[edgeId]` holds copied `{ east, north }` points in travel order from node through piece to node, omitting
-- consecutive duplicates. Each reverse edge has its own reversed copy. `gaps` lists `{ from, to, metres }` once
-- per distinct node pair with ends within both limits, sorted by node number. The shortest such horizontal
-- distance between ends is reported without adding a connection.
--
-- `closeChanged` compares `(oldGraph, oldShapes)` against `(newGraph, newShapes)`, indexing new directed edges by
-- their first and last `{ east, north }` points and closing on `oldGraph` through `RoadGraph.closeEdge` every open
-- edge that has no edge in `newGraph` with the exact same point list, `width`, `height` and open state. `newGraph` is
-- never modified.
--
-- `compare` evaluates baseline routes `{ from = { east, north }, to = { east, north }, metres }` on a graph for a
-- `vehicle` by matching `from` and `to` to the nearest node within `within` metres, planning with `RoadGraph.route`,
-- and reporting `{ from, to, baseline, length, difference, edges }` (`difference = length - baseline`) or
-- `{ from, to, baseline, reason }` for each route not found.
--
-- Not known until the P01 game probe and in-game verification (none of these functions have been tried in the game
-- yet): the horizontal axes, signs and `metresPerUnit`
-- (`Units.frame`), whether `y` is vertical at the same scale on every map, whether splines run one-way from `t = 0`
-- to `t = 1` or carry two-way traffic (`options.direction`), and how `"maxWidth"`, `"maxHeight"` and AI system
-- defaults relate to usable lane width and clearance.
--
-- Every function returns a result or `nil` plus a reason and never raises. Every table argument (and nested road,
-- point, frame or route entry) with a metatable is refused before any field is read. Numbers are converted to floats
-- before arithmetic so Lua 5.4 integers do not wrap. Load `lua/bullshift/Units.lua` and `lua/bullshift/RoadGraph.lua` first;
-- loaded with `source()` this module defines `BullShiftRoadImport`, and loaded with `dofile` it also returns the table.

local Units = BullShiftUnits or error("load lua/bullshift/Units.lua before lua/bullshift/RoadImport.lua")
local RoadGraph = BullShiftRoadGraph or error("load lua/bullshift/RoadGraph.lua before lua/bullshift/RoadImport.lua")

local RoadImport = {}

--- Most splines, roads or baseline routes one call takes.
RoadImport.MAX_ROADS = 16384
--- Most sampled points one road holds.
RoadImport.MAX_SAMPLES = 4096
--- Default largest step along a spline in `read`, in game units.
RoadImport.DEFAULT_STEP = 5.0
--- Default horizontal snap radius and vertical clearance in `build`, in metres.
RoadImport.DEFAULT_JOIN = 2.0
RoadImport.DEFAULT_RISE = 2.0

local ENGINE_FUNCTIONS = { "getSplineLength", "getSplinePosition", "getIsSplineClosed", "getUserAttribute" }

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

--- Refuse a table with a metatable before reading any field; nil for plain tables and non-tables.
local function metatableProblem(value, what)
    if type(value) == "table" and getmetatable(value) ~= nil then
        return what .. " must be a plain table without a metatable"
    end
    return nil
end

--- Return the dense 1..n length of a plain list within `cap`, or nil and a reason naming `capName` when exceeded.
local function listLength(list, what, cap, capName)
    local problem = metatableProblem(list, what)
    if problem ~= nil then
        return nil, problem
    end
    if type(list) ~= "table" then
        return nil, what .. " must be a table"
    end
    local count = 0
    for _ in pairs(list) do -- bound: at most cap + 1 entries before refusal
        count = count + 1
        if count > cap then
            return nil, what .. " exceeds " .. capName .. " (" .. cap .. ")"
        end
    end
    for index = 1, count do -- bound: count <= cap
        if list[index] == nil then
            return nil, what .. " must be a list indexed 1 to n, entry " .. index .. " is missing"
        end
    end
    return count
end

--- Check that `engine` is a plain table holding the four spline query functions; nil when valid, else the reason.
local function engineProblem(engine)
    local problem = metatableProblem(engine, "engine")
    if problem ~= nil then
        return problem
    end
    if type(engine) ~= "table" then
        return "engine must be a table of spline functions"
    end
    for _, name in ipairs(ENGINE_FUNCTIONS) do -- bound: four engine function names
        if type(engine[name]) ~= "function" then
            return "engine." .. name .. " must be a function"
        end
    end
    return nil
end

--- Validate `defaults` for `read` and return `{ width, height, step }` as floats, or nil and the reason.
local function parseDefaults(defaults)
    local problem = metatableProblem(defaults, "defaults")
    if problem ~= nil then
        return nil, problem
    end
    if type(defaults) ~= "table" or not isPositive(defaults.width) or not isPositive(defaults.height) then
        return nil, "defaults must provide positive finite width and height"
    end
    local step = defaults.step == nil and RoadImport.DEFAULT_STEP or defaults.step
    if not isPositive(step) then
        return nil, "defaults.step must be a positive finite number"
    end
    return { width = defaults.width * 1.0, height = defaults.height * 1.0, step = step * 1.0 }
end

--- Extract `{ key, id }` entries from list or set `splines` sorted by `key`, or nil and a reason on bad key or cap.
local function collectSplines(splines)
    local problem = metatableProblem(splines, "splines")
    if problem ~= nil then
        return nil, problem
    end
    if type(splines) ~= "table" then
        return nil, "splines must be a table"
    end
    local cap = RoadImport.MAX_ROADS
    local raw = {}
    for key, value in pairs(splines) do -- bound: at most cap + 1 entries before refusal
        if type(key) ~= "number" then
            return nil, "splines keys must be numbers"
        end
        if #raw >= cap then
            return nil, "splines exceed MAX_ROADS (" .. cap .. ")"
        end
        local id = type(value) == "number" and value or key
        raw[#raw + 1] = { key = key, id = id }
    end
    table.sort(raw, function(a, b) return a.key < b.key end)
    return raw
end

--- Parse an optional positive number or numeric text attribute; returns the float or nil and a skip reason.
local function parseAttribute(raw, fallback, name)
    if raw == nil then
        return fallback
    end
    local value = nil
    if type(raw) == "number" then
        value = raw
    elseif type(raw) == "string" then
        value = tonumber(raw)
    end
    if not isPositive(value) then
        return nil, name .. " must be a positive finite number"
    end
    return value * 1.0
end

--- Sample one spline from t = 0 to t = 1 within MAX_SAMPLES; returns points, or nil, kind ("cap"|"error"|"skip"), why.
local function sampleSpline(engine, id, length, step, closed)
    local minSegments = closed and 2 or 1
    local segments = math.max(minSegments, math.ceil(length / step))
    local cap = RoadImport.MAX_SAMPLES
    if not (segments <= cap - 1) then
        return nil, "cap", "spline exceeds MAX_SAMPLES (" .. cap .. ") samples"
    end
    local points = {}
    for index = 0, segments do -- bound: segments + 1 <= RoadImport.MAX_SAMPLES
        local t = index == segments and 1.0 or (index == 0 and 0.0 or index / segments)
        local ok, x, y, z = pcall(engine.getSplinePosition, id, t)
        if not ok then
            return nil, "error", "getSplinePosition failed: " .. tostring(x)
        end
        if not isFinite(x) or not isFinite(y) or not isFinite(z) then
            return nil, "skip", "spline position is not finite"
        end
        points[index + 1] = { x = x * 1.0, y = y * 1.0, z = z * 1.0 }
    end
    return points
end

--- Read the shared spline metadata. The fingerprint uses a fixed marker for each absent clearance.
local function splineInfo(engine, id, cfg)
    if not isFinite(id) then
        return nil, "skip", "spline id is not finite"
    end
    local okLen, length = pcall(engine.getSplineLength, id)
    if not okLen then
        return nil, "error", "getSplineLength failed: " .. tostring(length)
    end
    if not isPositive(length) then
        return nil, "skip", "spline length must be a positive finite number"
    end
    local okClosed, closed = pcall(engine.getIsSplineClosed, id)
    if not okClosed then
        return nil, "error", "getIsSplineClosed failed: " .. tostring(closed)
    end
    if type(closed) ~= "boolean" then
        return nil, "error", "getIsSplineClosed must return a boolean"
    end
    local okW, rawW = pcall(engine.getUserAttribute, id, "maxWidth")
    if not okW then
        return nil, "error", "getUserAttribute failed: " .. tostring(rawW)
    end
    local width, wReason = parseAttribute(rawW, cfg.width, "maxWidth")
    if width == nil then
        return nil, "skip", wReason
    end
    local okH, rawH = pcall(engine.getUserAttribute, id, "maxHeight")
    if not okH then
        return nil, "error", "getUserAttribute failed: " .. tostring(rawH)
    end
    local height, hReason = parseAttribute(rawH, cfg.height, "maxHeight")
    if height == nil then
        return nil, "skip", hReason
    end
    return { length = length * 1.0, closed = closed, width = width, height = height }
end

--- Read one spline entry through `engine`; returns `{ length, road }`, or nil, kind ("cap"|"error"|"skip"), reason.
local function readOneSpline(engine, id, cfg)
    local info, kind, reason = splineInfo(engine, id, cfg)
    if not info then
        return nil, kind, reason
    end
    local points, problem, why = sampleSpline(engine, id, info.length, cfg.step, info.closed)
    if not points then
        return nil, problem, why
    end
    return { length = info.length, road = { points = points, width = info.width,
        height = info.height, closed = info.closed } }
end

--- Compare two 3D game points by `x`, then `z`, then `y`; returns -1, 1 or 0.
local function comparePoint(a, b)
    if a.x ~= b.x then
        return a.x < b.x and -1 or 1
    end
    if a.z ~= b.z then
        return a.z < b.z and -1 or 1
    end
    if a.y ~= b.y then
        return a.y < b.y and -1 or 1
    end
    return 0
end

--- Order two sampled roads by first point (`x`, `z`, `y`), then `length`, then remaining geometry and attributes.
local function roadBefore(a, b)
    local ap, bp = a.road.points, b.road.points
    local first = comparePoint(ap[1], bp[1])
    if first ~= 0 then
        return first < 0
    end
    if a.length ~= b.length then
        return a.length < b.length
    end
    local limit = math.min(#ap, #bp)
    for index = 2, limit do -- bound: limit <= RoadImport.MAX_SAMPLES
        local cmp = comparePoint(ap[index], bp[index])
        if cmp ~= 0 then
            return cmp < 0
        end
    end
    if #ap ~= #bp then
        return #ap < #bp
    end
    if a.road.width ~= b.road.width then
        return a.road.width < b.road.width
    end
    if a.road.height ~= b.road.height then
        return a.road.height < b.road.height
    end
    return not a.road.closed and b.road.closed
end

--- Sample road splines from `engine` and `splines` using `defaults = { width, height, step = 5 }`.
-- Returns `roads, { skipped = { { index = <key>, reason = <text> }, ... } }`, or `nil` and the reason.
function RoadImport.read(engine, splines, defaults)
    local problem = engineProblem(engine)
    if problem ~= nil then
        return nil, problem
    end
    local cfg, cfgReason = parseDefaults(defaults)
    if cfg == nil then
        return nil, cfgReason
    end
    local raw, rawReason = collectSplines(splines)
    if raw == nil then
        return nil, rawReason
    end
    local kept, skipped = {}, {}
    for index = 1, #raw do -- bound: #raw <= RoadImport.MAX_ROADS
        local entry, kind, reason = readOneSpline(engine, raw[index].id, cfg)
        if entry ~= nil then
            kept[#kept + 1] = entry
        elseif kind == "skip" then
            skipped[#skipped + 1] = { index = raw[index].key, reason = reason }
        else
            return nil, reason
        end
    end
    table.sort(kept, roadBefore)
    local roads = {}
    for index = 1, #kept do -- bound: #kept <= RoadImport.MAX_ROADS
        local road = kept[index].road
        road.id = string.format("spline-%d", index)
        roads[index] = road
    end
    return roads, { skipped = skipped }
end

--- Validate `options` for `build` and return `{ frame, scale, join, rise, both }`, or nil and the reason.
local function parseBuildOptions(options)
    local problem = metatableProblem(options, "options")
    if problem ~= nil then
        return nil, problem
    end
    if type(options) ~= "table" then
        return nil, "options must be a table"
    end
    problem = metatableProblem(options.frame, "frame")
    if problem ~= nil then
        return nil, problem
    end
    local _, frameReason = Units.toMap(options.frame, { x = 0, z = 0 })
    if frameReason ~= nil then
        return nil, frameReason
    end
    if options.direction ~= "forward" and options.direction ~= "both" then
        return nil, "options.direction must be \"forward\" or \"both\""
    end
    local join = options.join == nil and RoadImport.DEFAULT_JOIN or options.join
    if not isPositive(join) then
        return nil, "options.join must be a positive finite number"
    end
    local rise = options.rise == nil and RoadImport.DEFAULT_RISE or options.rise
    if not isNonNegative(rise) then
        return nil, "options.rise must be a finite number from zero up"
    end
    return {
        frame = options.frame,
        scale = options.frame.metresPerUnit * 1.0,
        join = join * 1.0,
        rise = rise * 1.0,
        both = options.direction == "both",
    }
end

--- Convert one road's 3D game points to metric `{ east, north, up }` points, or nil and the reason.
local function convertPoints(road, closed, cfg)
    local count, reason = listLength(road.points, "road " .. road.id .. " points",
        RoadImport.MAX_SAMPLES, "MAX_SAMPLES")
    if count == nil then
        return nil, reason
    end
    local minPoints = closed and 3 or 2
    if count < minPoints then
        return nil, "road " .. road.id .. " needs at least " .. minPoints .. " points"
    end
    local points = {}
    for index = 1, count do -- bound: count <= RoadImport.MAX_SAMPLES
        local point = road.points[index]
        local problem = metatableProblem(point, "road point")
        if problem ~= nil then
            return nil, problem
        end
        if type(point) ~= "table" or not isFinite(point.y) then
            return nil, "road " .. road.id .. ": point must have finite x, y and z"
        end
        local mapPos, mapReason = Units.toMap(cfg.frame, point)
        if mapPos == nil then
            return nil, "road " .. road.id .. ": " .. mapReason
        end
        local up = (point.y * 1.0) * cfg.scale
        if not isFinite(up) or not isFinite(mapPos.east / cfg.join) or not isFinite(mapPos.north / cfg.join) then
            return nil, "road " .. road.id .. ": point coordinates are too large for a double"
        end
        points[index] = { east = mapPos.east, north = mapPos.north, up = up }
        if index > 1 and Units.distance(points[index - 1], points[index]) == nil then
            return nil, "road " .. road.id .. ": segment distance is too large for a double"
        end
    end
    return points
end

--- Validate and convert every road of `roads` into `{ id, width, height, closed, points }`, or nil and the reason.
local function convertRoads(roads, cfg)
    local count, reason = listLength(roads, "roads", RoadImport.MAX_ROADS, "MAX_ROADS")
    if count == nil then
        return nil, reason
    end
    local converted, seenIds = {}, {}
    for index = 1, count do -- bound: count <= RoadImport.MAX_ROADS
        local road = roads[index]
        local problem = metatableProblem(road, "road")
        if problem ~= nil then
            return nil, problem
        end
        if type(road) ~= "table" or not isText(road.id) then
            return nil, "each road must be a table with a non-empty string id"
        end
        if seenIds[road.id] then
            return nil, "road id " .. road.id .. " is repeated"
        end
        seenIds[road.id] = true
        if not isPositive(road.width) or not isPositive(road.height) then
            return nil, "road " .. road.id .. ": width and height must be positive finite numbers"
        end
        if road.closed ~= nil and type(road.closed) ~= "boolean" then
            return nil, "road " .. road.id .. ": closed must be a boolean"
        end
        local closed = road.closed == true
        local points, ptReason = convertPoints(road, closed, cfg)
        if points == nil then
            return nil, ptReason
        end
        converted[index] = { id = road.id, width = road.width * 1.0, height = road.height * 1.0,
            closed = closed, points = points }
    end
    return converted
end

--- Insert `item` into 2D spatial grid `grid` of cell size `join` at `{ east, north }`.
local function gridPut(grid, join, pos, item)
    local cx = math.floor(pos.east / join) * 1.0
    local cy = math.floor(pos.north / join) * 1.0
    local col = grid[cx]
    if col == nil then
        col = {}
        grid[cx] = col
    end
    local cell = col[cy]
    if cell == nil then
        cell = {}
        col[cy] = cell
    end
    cell[#cell + 1] = item
end

--- Return the horizontal distance in metres when `a` and `b` lie within `(join, rise)`, else nil.
local function joinDistance(a, b, join, rise)
    if math.abs(a.up - b.up) > rise then
        return nil
    end
    local dist = Units.distance(a, b)
    if dist == nil or dist > join then
        return nil
    end
    return dist
end

--- Project `point` horizontally onto segment `a -- b`; returns clamped `t` in `[0, 1]` and `{ east, north, up }`.
local function projectOnSegment(point, a, b)
    local dx, dy = b.east - a.east, b.north - a.north
    local scale = math.max(math.abs(dx), math.abs(dy))
    if scale == 0 then
        return 0.0, { east = a.east, north = a.north, up = a.up }
    end
    local ux, uy = dx / scale, dy / scale
    local vx, vy = (point.east - a.east) / scale, (point.north - a.north) / scale
    local t = (vx * ux + vy * uy) / (ux * ux + uy * uy)
    if not (t > 0) then
        t = 0.0
    elseif t >= 1 then
        t = 1.0
    end
    return t, { east = a.east + t * dx, north = a.north + t * dy, up = a.up + t * (b.up - a.up) }
end

--- Index one open end and record the driving distance to each segment reached within `join` from that end.
local function indexEnd(ends, grid, roadIndex, pts, start, step, join)
    local p = pts[start]
    local entry = { index = #ends + 1, roadIndex = roadIndex, east = p.east, north = p.north, up = p.up,
        first = step == 1, approach = {} }
    local driven = 0.0
    for offset = 0, #pts - 2 do -- bound: #pts <= RoadImport.MAX_SAMPLES
        local i = start + step * offset
        entry.approach[math.min(i, i + step)] = driven
        driven = driven + Units.distance(pts[i], pts[i + step]) -- adjacent distances checked in convertPoints
        if driven > join then
            break
        end
    end
    ends[entry.index] = entry
    gridPut(grid, join, p, entry)
end

--- Keep the nearest interior projection, excluding the end's own first `join` metres and end-to-end loops.
local function testSplitCandidate(road, roadIndex, seg, endIndex, endEntry, cfg, best)
    local pts = road.points
    local own = endEntry.roadIndex == roadIndex
    if own then
        if joinDistance(pts[1], pts[#pts], cfg.join, cfg.rise) ~= nil then
            return
        end
    elseif joinDistance(endEntry, pts[1], cfg.join, cfg.rise) ~= nil
        or joinDistance(endEntry, pts[#pts], cfg.join, cfg.rise) ~= nil then
        return
    end
    local t, q = projectOnSegment(endEntry, pts[seg], pts[seg + 1])
    local dist = joinDistance(endEntry, q, cfg.join, cfg.rise)
    if dist == nil then
        return
    end
    if own and endEntry.approach[seg] ~= nil then
        local start = endEntry.first and pts[seg] or pts[seg + 1]
        local partial = Units.distance(start, q)
        if partial == nil or endEntry.approach[seg] + partial <= cfg.join then
            return
        end
    end
    local normSeg, normT = seg, t
    if normT == 1 and normSeg < #pts - 1 then
        normSeg, normT, q = normSeg + 1, 0.0, pts[normSeg + 1]
    end
    if (normSeg == 1 and normT == 0) or (normSeg == #pts - 1 and normT == 1) then
        return
    end
    local prior = best[endIndex]
    if prior == nil or dist < prior.dist or (dist == prior.dist and
        (normSeg < prior.seg or (normSeg == prior.seg and normT < prior.t))) then
        best[endIndex] = { seg = normSeg, t = normT, point = q, dist = dist, own = own }
    end
end

--- Probe `endGrid` (or `ends` when a single synthetic segment spans more cells than `#ends`) for splits on `seg`.
local function scanSegmentSplits(road, roadIndex, seg, endGrid, ends, cfg, best, seen, stamp)
    local a, b = road.points[seg], road.points[seg + 1]
    local minE, maxE = math.min(a.east, b.east), math.max(a.east, b.east)
    local minN, maxN = math.min(a.north, b.north), math.max(a.north, b.north)
    local minX = math.floor(minE / cfg.join) * 1.0 - 1.0
    local maxX = math.floor(maxE / cfg.join) * 1.0 + 1.0
    local minY = math.floor(minN / cfg.join) * 1.0 - 1.0
    local maxY = math.floor(maxN / cfg.join) * 1.0 + 1.0
    local spanX, spanY = (maxX - minX) + 1.0, (maxY - minY) + 1.0
    if spanX * spanY <= #ends then
        local stepsX = math.floor(spanX)
        local stepsY = math.floor(spanY)
        for ix = 0, stepsX - 1 do -- bound: stepsX * stepsY <= #ends <= 2 * RoadImport.MAX_ROADS
            local col = endGrid[minX + ix]
            if col ~= nil then
                for iy = 0, stepsY - 1 do -- bound: stepsX * stepsY <= #ends
                    local cell = col[minY + iy]
                    if cell ~= nil then
                        for k = 1, #cell do -- bound: #cell <= #ends
                            local entry = cell[k]
                            if seen[entry.index] ~= stamp then
                                seen[entry.index] = stamp
                                testSplitCandidate(road, roadIndex, seg, entry.index, entry, cfg, best)
                            end
                        end
                    end
                end
            end
        end
        return
    end
    for index = 1, #ends do -- bound: #ends <= 2 * RoadImport.MAX_ROADS
        local entry = ends[index]
        if entry.east >= minE - cfg.join and entry.east <= maxE + cfg.join
            and entry.north >= minN - cfg.join and entry.north <= maxN + cfg.join then
            testSplitCandidate(road, roadIndex, seg, index, entry, cfg, best)
        end
    end
end

--- Return the horizontally farthest interior sample outside the origin's join or rise limit, first on ties.
local function loopSplit(pts, origin, cfg)
    local bestIndex, bestDist = nil, -1.0
    for index = 2, #pts - 1 do -- bound: interior samples of one road or piece, at most RoadImport.MAX_SAMPLES
        local dist = Units.distance(origin, pts[index]) or -1.0
        if joinDistance(origin, pts[index], cfg.join, cfg.rise) == nil and dist > bestDist then
            bestIndex, bestDist = index, dist
        end
    end
    if bestIndex then
        return { seg = bestIndex, t = 0.0, point = pts[bestIndex] }
    end
end

--- Ensure a closed road or self-meeting loop has an interior split outside `(join, rise)` from `pts[1]`.
local function ensureLoopSplit(road, splits, cfg)
    local pts = road.points
    if not road.closed and joinDistance(pts[1], pts[#pts], cfg.join, cfg.rise) == nil then
        return true
    end
    for index = 1, #splits do -- bound: #splits <= 2 * RoadImport.MAX_ROADS
        if joinDistance(pts[1], splits[index].point, cfg.join, cfg.rise) == nil then
            return true
        end
    end
    local split = loopSplit(pts, pts[1], cfg)
    if split then
        splits[#splits + 1] = split
    elseif road.closed then
        return nil, "closed road " .. road.id .. " lies within one join radius and cannot form two edges"
    end
    return true
end

--- Slice `pts` at sorted, deduplicated `splits` into contiguous sub-polylines of at least 2 points each.
local function sliceRoad(pts, splits)
    if #splits == 0 then
        return { pts }
    end
    table.sort(splits, function(a, b)
        return a.seg < b.seg or (a.seg == b.seg and a.t < b.t)
    end)
    local unique = { splits[1] }
    for index = 2, #splits do -- bound: #splits <= 2 * RoadImport.MAX_ROADS + 1
        local prev, curr = unique[#unique], splits[index]
        if not (curr.seg == prev.seg and curr.t == prev.t) and Units.distance(prev.point, curr.point) ~= 0 then
            unique[#unique + 1] = curr
        end
    end
    local pieces, current, cursor = {}, { pts[1] }, 1
    for seg = 1, #pts - 1 do -- bound: #pts - 1 < RoadImport.MAX_SAMPLES
        for _ = cursor, #unique do -- bound: remaining unique splits on this road
            if cursor > #unique or unique[cursor].seg ~= seg then
                break
            end
            local sp = unique[cursor].point
            current[#current + 1] = sp
            pieces[#pieces + 1] = current
            current = { sp }
            cursor = cursor + 1
        end
        if seg < #pts - 1 then
            if not (cursor <= #unique and unique[cursor].seg == seg + 1 and unique[cursor].t == 0) then
                current[#current + 1] = pts[seg + 1]
            end
        else
            current[#current + 1] = pts[#pts]
        end
    end
    pieces[#pieces + 1] = current
    return pieces
end

--- Split at nearby open ends and subdivide loops, including those cut off by a road meeting its own interior.
-- A closed road wholly inside one join radius gets `false` instead of pieces and a `{ id, reason }` entry in `skipped`.
local function splitAllRoads(roads, cfg)
    local ends, endGrid = {}, {}
    for index = 1, #roads do -- bound: #roads <= RoadImport.MAX_ROADS
        local road = roads[index]
        if not road.closed then
            indexEnd(ends, endGrid, index, road.points, 1, 1, cfg.join)
            indexEnd(ends, endGrid, index, road.points, #road.points, -1, cfg.join)
        end
    end
    local allPieces, skipped, seen, stamp = {}, {}, {}, 0
    for rIndex = 1, #roads do -- bound: #roads <= RoadImport.MAX_ROADS
        local road = roads[rIndex]
        local splits, selfMeeting = {}, false
        if #ends > 0 then
            local best = {}
            for seg = 1, #road.points - 1 do -- bound: #road.points - 1 < RoadImport.MAX_SAMPLES
                stamp = stamp + 1
                scanSegmentSplits(road, rIndex, seg, endGrid, ends, cfg, best, seen, stamp)
            end
            local indices = {}
            for index in pairs(best) do -- bound: at most two ends per road
                indices[#indices + 1] = index
            end
            table.sort(indices)
            for _, index in ipairs(indices) do -- bound: populated ends <= 2 * RoadImport.MAX_ROADS
                splits[#splits + 1] = best[index]
                selfMeeting = selfMeeting or best[index].own
            end
        end
        local ok, reason = ensureLoopSplit(road, splits, cfg)
        local pieces = ok and sliceRoad(road.points, splits)
        if not ok then
            skipped[#skipped + 1] = { id = road.id, reason = reason }
        elseif selfMeeting then
            -- Only the outer pieces touch the original ends. Split the last first to keep the first index stable.
            for _, index in ipairs({ #pieces, 1 }) do -- bound: two outer pieces
                local extra = {}
                local split, why = ensureLoopSplit({ points = pieces[index] }, extra, cfg)
                if not split then
                    return nil, why
                end
                if #extra > 0 then
                    local halves = sliceRoad(pieces[index], extra)
                    pieces[index] = halves[1]
                    table.insert(pieces, index + 1, halves[2])
                end
            end
        end
        allPieces[rIndex] = pieces
    end
    return allPieces, skipped
end

--- Find the nearest eligible first member and the closest end of each nearby node in the same grid pass.
local function nearbyNodes(nodeGrid, point, cfg)
    local cx = math.floor(point.east / cfg.join) * 1.0
    local cy = math.floor(point.north / cfg.join) * 1.0
    local bestNode, bestDist, nearby = nil, nil, {}
    for dx = -1, 1 do -- bound: 3 neighbour columns
        local col = nodeGrid[cx + dx]
        if col ~= nil then
            for dy = -1, 1 do -- bound: 3 neighbour rows (9 cells around point)
                local cell = col[cy + dy]
                if cell ~= nil then
                    for k = 1, #cell do -- bound: piece ends placed in one join cell
                        local entry = cell[k]
                        local node = entry.node
                        local dist = joinDistance(entry.point, point, cfg.join, cfg.rise)
                        if dist ~= nil then
                            nearby[node] = math.min(nearby[node] or dist, dist)
                            if entry.point == node.first and (bestNode == nil or dist < bestDist or
                                (dist == bestDist and node.order < bestNode.order)) then
                                bestNode, bestDist = node, dist
                            end
                        end
                    end
                end
            end
        end
    end
    return bestNode, nearby
end

--- Merge only against first members. Record the shortest gap for each distinct pair of nearby nodes.
local function resolveNode(graph, nodeGrid, state, point, cfg)
    local bestNode, nearby = nearbyNodes(nodeGrid, point, cfg)
    if bestNode ~= nil then
        state.joins = state.joins + 1
    else
        local order = graph.nodeCount + 1
        local id = string.format("node-%d", order)
        local added, reason = RoadGraph.addNode(graph, id, { east = point.east, north = point.north })
        if not added then
            return nil, reason
        end
        bestNode = { id = id, order = order, first = point }
        state.adj[id] = {}
        state.nodeOrder[order] = id
    end
    gridPut(nodeGrid, cfg.join, point, { node = bestNode, point = point })
    nearby[bestNode] = nil
    for other, dist in pairs(nearby) do -- bound: nearby nodes <= RoadGraph.MAX_NODES
        local from, to = bestNode, other
        if from.order > to.order then
            from, to = to, from
        end
        local key = from.id .. "/" .. to.id
        local gap = state.gapByPair[key]
        if gap == nil then
            gap = { from = from.id, to = to.id, metres = dist }
            state.gapByPair[key] = gap
            state.gaps[#state.gaps + 1] = gap
        elseif dist < gap.metres then
            gap.metres = dist
        end
    end
    return bestNode
end

--- Compute horizontal length of `piece`, adding straight distances from merged `fromPos` and `toPos` to piece ends.
local function pieceLength(fromPos, toPos, piece)
    local startDist, startReason = Units.distance(fromPos, piece[1])
    if startDist == nil then
        return nil, startReason
    end
    local total = startDist + 0.0
    for index = 1, #piece - 1 do -- bound: #piece - 1 < RoadImport.MAX_SAMPLES
        local segDist, segReason = Units.distance(piece[index], piece[index + 1])
        if segDist == nil then
            return nil, segReason
        end
        total = total + segDist
    end
    local endDist, endReason = Units.distance(piece[#piece], toPos)
    if endDist == nil then
        return nil, endReason
    end
    total = total + endDist
    if not isFinite(total) then
        return nil, "edge length is too large for a double"
    end
    local straight, straightReason = Units.distance(fromPos, toPos)
    if straight == nil then
        return nil, straightReason
    end
    if total < straight and straight - total <= straight * 1e-12 then
        total = straight
    end
    return total
end

--- Copy the node-to-node polyline in travel order, skipping consecutive equal horizontal positions.
local function pieceShape(fromPos, toPos, piece, back)
    local shape = {}
    for step = 0, #piece + 1 do -- bound: piece samples and two node positions
        local index = back and #piece + 1 - step or step
        local point = index == 0 and fromPos or index == #piece + 1 and toPos or piece[index]
        local prev = shape[#shape]
        if prev == nil or prev.east ~= point.east or prev.north ~= point.north then
            shape[#shape + 1] = { east = point.east, north = point.north }
        end
    end
    return shape
end

local function link(adj, from, to)
    local a, b = adj[from], adj[to]
    a[#a + 1], b[#b + 1] = to, from
end

--- Resolve nodes and add forward (and optional `/back`) edges and shapes for one road's split pieces.
local function addRoadPieces(graph, road, pieces, nodeGrid, state, roadNodes, cfg)
    local kept = {}
    for index = 1, #pieces do -- bound: 2 * RoadImport.MAX_ROADS end splits, three loop splits and one initial piece
        local piece = pieces[index]
        local from, fromReason = resolveNode(graph, nodeGrid, state, piece[1], cfg)
        if from == nil then
            return nil, fromReason
        end
        local to, toReason = resolveNode(graph, nodeGrid, state, piece[#piece], cfg)
        if to == nil then
            return nil, toReason
        end
        roadNodes[from.id], roadNodes[to.id] = true, true
        local split = from == to and loopSplit(piece, from.first, cfg)
        if split then
            local turn, reason = resolveNode(graph, nodeGrid, state, split.point, cfg)
            if not turn then return nil, reason end
            roadNodes[turn.id] = true
            state.joins = state.joins + 1 -- The second half starts at the first half's resolved endpoint.
            local halves = sliceRoad(piece, { split })
            kept[#kept + 1] = { from = from.id, to = turn.id, piece = halves[1] }
            kept[#kept + 1] = { from = turn.id, to = to.id, piece = halves[2] }
        elseif from ~= to then
            kept[#kept + 1] = { from = from.id, to = to.id, piece = piece }
        end
    end
    for index = 1, #kept do -- bound: at most two legs per original piece
        local item = kept[index]
        local edgeId = #kept == 1 and road.id or string.format("%s/%d", road.id, index)
        local fromPos, toPos = graph.nodes[item.from], graph.nodes[item.to]
        local length, lenReason = pieceLength(fromPos, toPos, item.piece)
        if length == nil then
            return nil, lenReason
        end
        local rev, reason = RoadGraph.addEdge(graph, { id = edgeId, from = item.from, to = item.to,
            length = length, width = road.width, height = road.height })
        if rev == nil then
            return nil, reason
        end
        state.shapes[edgeId] = pieceShape(fromPos, toPos, item.piece, false)
        link(state.adj, item.from, item.to)
        if cfg.both then
            local backRev, backReason = RoadGraph.addEdge(graph, { id = edgeId .. "/back", from = item.to,
                to = item.from, length = length, width = road.width, height = road.height })
            if backRev == nil then
                return nil, backReason
            end
            state.shapes[edgeId .. "/back"] = pieceShape(fromPos, toPos, item.piece, true)
        end
    end
    return true
end

--- Label weak components once in node order. Closures and clearance still need a directed route check.
local function labelNodes(adj, nodeOrder)
    local nodeCount = #nodeOrder
    local componentOf, components = {}, 0
    for startIndex = 1, nodeCount do -- bound: nodeCount <= RoadGraph.MAX_NODES
        local startId = nodeOrder[startIndex]
        if componentOf[startId] == nil then
            components = components + 1
            componentOf[startId] = components
            local queue, head = { startId }, 1
            for _ = 1, nodeCount do -- bound: at most nodeCount nodes in one component
                if head > #queue then
                    break
                end
                local current = queue[head]
                head = head + 1
                local neighbours = adj[current]
                for k = 1, #neighbours do -- bound: 2 * RoadGraph.MAX_EDGES undirected incidences
                    local nextId = neighbours[k]
                    if componentOf[nextId] == nil then
                        componentOf[nextId] = components
                        queue[#queue + 1] = nextId
                    end
                end
            end
        end
    end
    return componentOf, components
end

--- Reuse imported labels. Directly constructed graphs have no import order, so number by sorted node id.
function RoadImport.components(graph)
    local _, reason = RoadGraph.edge(graph, "")
    if reason ~= "no edge  in the graph" then
        return nil, reason
    end
    if graph.componentOf then
        return graph.componentOf
    end
    local ids, adj = {}, {}
    for id in pairs(graph.nodes) do -- bound: graph.nodeCount <= RoadGraph.MAX_NODES
        ids[#ids + 1], adj[id] = id, {}
    end
    for _, edge in pairs(graph.edges) do -- bound: graph.edgeCount <= RoadGraph.MAX_EDGES
        link(adj, edge.from, edge.to)
    end
    table.sort(ids)
    local labels = labelNodes(adj, ids)
    return labels
end

--- Count input roads that share no component with any other road.
local function countIsolated(componentOf, roadNodeSets)
    local roadsPerComp, roadComp = {}, {}
    for rIndex = 1, #roadNodeSets do -- bound: #roadNodeSets <= RoadImport.MAX_ROADS
        local firstNode = next(roadNodeSets[rIndex])
        local comp = componentOf[firstNode]
        roadComp[rIndex] = comp
        roadsPerComp[comp] = (roadsPerComp[comp] or 0) + 1
    end
    local isolated = 0
    for rIndex = 1, #roadNodeSets do -- bound: #roadNodeSets <= RoadImport.MAX_ROADS
        if roadsPerComp[roadComp[rIndex]] == 1 then
            isolated = isolated + 1
        end
    end
    return isolated
end

--- Order two node ids deterministically, numbering `"node-<n>"` ids before lexicographical fallback.
local function nodeBefore(a, b)
    local na = tonumber(string.match(a, "^node%-([1-9]%d*)$"))
    local nb = tonumber(string.match(b, "^node%-([1-9]%d*)$"))
    if na ~= nil and nb ~= nil and na ~= nb then
        return na < nb
    end
    return a < b
end

--- Build a `BullShiftRoadGraph` for `mapId` from `roads` using `options = { frame, join = 2, rise = 2, direction }`.
-- An open end can split its own interior within join and rise only beyond join metres of driving from that end.
-- Nearby opposite ends use the loop rule. A closed road wholly inside one join radius is left out and listed in
-- `skipped` as `{ id, reason }`. Returns `nil` and the reason on failure, otherwise
-- `graph, { nodes, edges, joins, components, isolated, shapes, gaps, skipped }`. Each `shapes[edgeId]` is a separate
-- list of
-- copied `{ east, north }` points from node to node in travel order without consecutive duplicates. `gaps` lists
-- `{ from, to, metres }` in node number order once per unmerged pair, using the closest ends within join and rise.
function RoadImport.build(mapId, roads, options)
    local graph, graphReason = RoadGraph.new(mapId)
    if graph == nil then
        return nil, graphReason
    end
    local cfg, optReason = parseBuildOptions(options)
    if cfg == nil then
        return nil, optReason
    end
    local converted, convReason = convertRoads(roads, cfg)
    if converted == nil then
        return nil, convReason
    end
    local allPieces, skipped = splitAllRoads(converted, cfg)
    local nodeGrid, roadNodeSets = {}, {}
    local state = { joins = 0, adj = {}, nodeOrder = {}, shapes = {}, gaps = {}, gapByPair = {} }
    for rIndex = 1, #converted do -- bound: #converted <= RoadImport.MAX_ROADS
        if allPieces[rIndex] then
            local nodes = {}
            roadNodeSets[#roadNodeSets + 1] = nodes
            local ok, reason = addRoadPieces(graph, converted[rIndex], allPieces[rIndex], nodeGrid, state, nodes, cfg)
            if not ok then
                return nil, reason
            end
        end
    end
    local components
    graph.componentOf, components = labelNodes(state.adj, state.nodeOrder)
    local isolated = countIsolated(graph.componentOf, roadNodeSets)
    table.sort(state.gaps, function(a, b)
        if a.from ~= b.from then
            return nodeBefore(a.from, b.from)
        end
        return nodeBefore(a.to, b.to)
    end)
    return graph, {
        nodes = graph.nodeCount,
        edges = graph.edgeCount,
        joins = state.joins,
        components = components,
        isolated = isolated,
        shapes = state.shapes,
        gaps = state.gaps,
        skipped = skipped,
    }
end

--- Return the nearest node id in `graph` within `within` metres of `position`, breaking ties by `nodeBefore`.
local function nearestNode(graph, position, within)
    local bestId, bestDist = nil, nil
    for id, nodePos in pairs(graph.nodes) do -- bound: graph.nodeCount <= RoadGraph.MAX_NODES
        local dist = Units.distance(position, nodePos)
        if dist ~= nil and dist <= within and (bestId == nil or dist < bestDist or
            (dist == bestDist and nodeBefore(id, bestId))) then
            bestId, bestDist = id, dist
        end
    end
    return bestId
end

--- Validate arguments of `compare`; returns the count of baseline routes, or nil and the reason.
local function compareProblem(graph, routes, vehicle, within)
    local _, edgeReason = RoadGraph.edge(graph, "")
    if edgeReason ~= "no edge  in the graph" then
        return nil, edgeReason
    end
    local problem = metatableProblem(vehicle, "vehicle")
    if problem ~= nil then
        return nil, problem
    end
    if type(vehicle) ~= "table" or not isPositive(vehicle.width) or not isPositive(vehicle.height) then
        return nil, "vehicle must have a width and a height that are finite numbers above zero"
    end
    if not isNonNegative(within) then
        return nil, "within must be a finite number from zero up"
    end
    local count, listReason = listLength(routes, "routes", RoadImport.MAX_ROADS, "MAX_ROADS")
    if count == nil then
        return nil, listReason
    end
    for index = 1, count do -- bound: count <= RoadImport.MAX_ROADS
        local item = routes[index]
        problem = metatableProblem(item, "route baseline")
        if problem ~= nil then
            return nil, problem
        end
        if type(item) ~= "table" or not isNonNegative(item.metres) then
            return nil, "route " .. index .. ": metres must be a finite number from zero up"
        end
        problem = metatableProblem(item.from, "route from") or metatableProblem(item.to, "route to")
        if problem ~= nil then
            return nil, problem
        end
        if Units.distance(item.from, item.from) == nil or Units.distance(item.to, item.to) == nil then
            return nil, "route " .. index .. ": from and to must have finite east and north in metres"
        end
    end
    return count
end

--- Compare `RoadGraph.route` on `graph` against baseline `routes = { { from, to, metres }, ... }` within `within` m.
-- Returns a list of `{ from, to, baseline, length, difference, edges }` or `{ from, to, baseline, reason }`,
-- or `nil` and the reason when an argument is invalid.
function RoadImport.compare(graph, routes, vehicle, within)
    local count, problem = compareProblem(graph, routes, vehicle, within)
    if count == nil then
        return nil, problem
    end
    local radius = within * 1.0
    local checkedVehicle = { width = vehicle.width * 1.0, height = vehicle.height * 1.0 }
    local results = {}
    for index = 1, count do -- bound: count <= RoadImport.MAX_ROADS
        local item = routes[index]
        local baseline = item.metres * 1.0
        local fromId = nearestNode(graph, item.from, radius)
        local toId = nearestNode(graph, item.to, radius)
        if fromId == nil then
            results[index] = { from = nil, to = toId, baseline = baseline,
                reason = string.format("no start node within %g m", radius) }
        elseif toId == nil then
            results[index] = { from = fromId, to = nil, baseline = baseline,
                reason = string.format("no goal node within %g m", radius) }
        else
            local planned, reason = RoadGraph.route(graph, fromId, toId, checkedVehicle)
            if planned == nil then
                results[index] = { from = fromId, to = toId, baseline = baseline, reason = reason }
            else
                results[index] = { from = fromId, to = toId, baseline = baseline,
                    length = planned.length, difference = planned.length - baseline, edges = planned.edges }
            end
        end
    end
    return results
end

--- Format a finite float so `-0.0`, `0.0` and Lua 5.4 integers produce identical text.
local function floatText(value)
    local num = value * 1.0
    if num == 0 then
        num = 0.0
    end
    return string.format("%.17g", num)
end

local ABSENT = { width = "-", height = "-" }

local function clearanceText(value)
    return value == "-" and value or floatText(value)
end

--- Read spline identity, clearances and three sample points in at most seven engine calls.
local function fingerprintOneSpline(engine, id)
    local info, kind, reason = splineInfo(engine, id, ABSENT)
    if not info then
        return nil, kind, reason
    end
    local parts = { floatText(id), floatText(info.length), info.closed and "1" or "0",
        clearanceText(info.width), clearanceText(info.height) }
    for _, t in ipairs({ 0.0, 0.5, 1.0 }) do -- bound: three fixed sample positions
        local okPos, x, y, z = pcall(engine.getSplinePosition, id, t)
        if not okPos then
            return nil, "error", "getSplinePosition failed: " .. tostring(x)
        end
        if not isFinite(x) or not isFinite(y) or not isFinite(z) then
            return nil, "skip"
        end
        parts[#parts + 1] = floatText(x) .. "," .. floatText(y) .. "," .. floatText(z)
    end
    return table.concat(parts, ":")
end

--- Build an order-independent digest of `splines` using at most seven engine calls per spline.
-- Returns the digest string, or `nil` and the failure reason.
function RoadImport.fingerprint(engine, splines)
    local problem = engineProblem(engine)
    if problem ~= nil then
        return nil, problem
    end
    local raw, rawReason = collectSplines(splines)
    if raw == nil then
        return nil, rawReason
    end
    local entries = {}
    for index = 1, #raw do -- bound: #raw <= RoadImport.MAX_ROADS
        local entry, kind, reason = fingerprintOneSpline(engine, raw[index].id)
        if entry ~= nil then
            entries[#entries + 1] = entry
        elseif kind ~= "skip" then
            return nil, reason
        end
    end
    table.sort(entries)
    return table.concat(entries, "\n")
end

--- Validate `graph` and `shapes` for `closeChanged`; returns edges ordered `1 .. edgeCount`, or nil and the reason.
local function graphEdgesAndShapes(graph, shapes, label)
    local _, edgeReason = RoadGraph.edge(graph, "")
    if edgeReason ~= "no edge  in the graph" then
        return nil, edgeReason
    end
    local problem = metatableProblem(shapes, label)
    if problem ~= nil or type(shapes) ~= "table" then
        return nil, problem or (label .. " must be a table of edge polylines")
    end
    for edgeId in pairs(shapes) do -- bound: graph.edgeCount + 1 before unknown edge refusal
        if not isText(edgeId) or graph.edges[edgeId] == nil then
            local shownId = type(edgeId) == "string" and edgeId or type(edgeId)
            return nil, label .. " names unknown edge " .. shownId
        end
    end
    local ordered = {}
    for _, edge in pairs(graph.edges) do -- bound: graph.edgeCount <= RoadGraph.MAX_EDGES
        ordered[edge.order] = edge
    end
    local maxPoints = RoadImport.MAX_SAMPLES + 2
    for order = 1, graph.edgeCount do -- bound: graph.edgeCount <= RoadGraph.MAX_EDGES
        local id = ordered[order].id
        local poly = shapes[id]
        if poly == nil then
            return nil, "missing shape for edge " .. id
        end
        local count, listReason = listLength(poly, "shape for edge " .. id, maxPoints, "MAX_SAMPLES")
        if count == nil or count < 2 then
            return nil, listReason or ("shape for edge " .. id .. " needs at least 2 points")
        end
        for i = 1, count do -- bound: count <= RoadImport.MAX_SAMPLES + 2
            local pt = poly[i]
            problem = metatableProblem(pt, "shape point")
            if problem ~= nil or type(pt) ~= "table" or not isFinite(pt.east) or not isFinite(pt.north) then
                return nil, problem or ("shape for edge " .. id .. ": point must have finite east and north")
            end
        end
    end
    return ordered
end

--- Key a directed polyline by its first and last map coordinates.
local function shapeEndsKey(shape)
    local first, last = shape[1], shape[#shape]
    return floatText(first.east) .. "," .. floatText(first.north) .. ">"
        .. floatText(last.east) .. "," .. floatText(last.north)
end

--- Report whether `oldEdge` (`oldShape`) and `newEdge` (`newShape`) match in shape, clearance and open state.
local function edgeUnchanged(oldEdge, oldShape, newEdge, newShape)
    if oldEdge.closed ~= newEdge.closed or #oldShape ~= #newShape
        or oldEdge.width * 1.0 ~= newEdge.width * 1.0 or oldEdge.height * 1.0 ~= newEdge.height * 1.0 then
        return false
    end
    for i = 1, #oldShape do -- bound: #oldShape <= RoadImport.MAX_SAMPLES + 2
        if oldShape[i].east * 1.0 ~= newShape[i].east * 1.0
            or oldShape[i].north * 1.0 ~= newShape[i].north * 1.0 then
            return false
        end
    end
    return true
end

--- Close on `oldGraph` every open edge missing an identical directed edge in `(newGraph, newShapes)`.
-- Keys `newGraph` edges by first and last point so comparison avoids an all-pairs scan. Never modifies `newGraph`.
-- Returns the ordered list of edge ids closed on `oldGraph`, or `nil` and the reason.
function RoadImport.closeChanged(oldGraph, oldShapes, newGraph, newShapes)
    local oldOrdered, oldReason = graphEdgesAndShapes(oldGraph, oldShapes, "oldShapes")
    if oldOrdered == nil then
        return nil, oldReason
    end
    local newOrdered, newReason = graphEdgesAndShapes(newGraph, newShapes, "newShapes")
    if newOrdered == nil then
        return nil, newReason
    end
    if oldGraph == newGraph then
        return nil, "oldGraph and newGraph must be distinct graphs"
    end
    local buckets = {}
    for order = 1, newGraph.edgeCount do -- bound: newGraph.edgeCount <= RoadGraph.MAX_EDGES
        local edge = newOrdered[order]
        local key = shapeEndsKey(newShapes[edge.id])
        local bucket = buckets[key]
        if bucket == nil then
            bucket = {}
            buckets[key] = bucket
        end
        bucket[#bucket + 1] = edge
    end
    local closed = {}
    for order = 1, oldGraph.edgeCount do -- bound: oldGraph.edgeCount <= RoadGraph.MAX_EDGES
        local oldEdge = oldOrdered[order]
        local oldShape = oldShapes[oldEdge.id]
        local bucket = buckets[shapeEndsKey(oldShape)]
        local matched = false
        if bucket ~= nil then
            for k = 1, #bucket do -- bound: #bucket <= newGraph.edgeCount <= RoadGraph.MAX_EDGES
                local newEdge = bucket[k]
                if edgeUnchanged(oldEdge, oldShape, newEdge, newShapes[newEdge.id]) then
                    matched = true
                    break
                end
            end
        end
        if not matched and not oldEdge.closed then
            local rev, closeReason = RoadGraph.closeEdge(oldGraph, oldEdge.id)
            if rev == nil then
                return nil, closeReason
            end
            closed[#closed + 1] = oldEdge.id
        end
    end
    return closed
end

BullShiftRoadImport = RoadImport
return RoadImport

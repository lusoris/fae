-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Unit and position conventions for the bullshift mod (work package P04, issue 144).
--
-- Quantities use SI units: lengths in metres, durations in seconds, speeds in
-- metres per second, masses in kilograms (handoff/evidence/recovered-early/
-- 03-architecture.md, "Typed SI units"). `convert` changes a value between two
-- units of one dimension and refuses any other pair. Each unit is stored as an
-- exact ratio to its SI unit, so 36 km/h converts to exactly 10 m/s.
-- Caller numbers are taken as floats before arithmetic. Large integers may
-- round to the nearest representable value instead of wrapping in a product.
--
-- Positions on the map are horizontal and in metres: `{ east = <m>, north = <m> }`.
-- The game's horizontal plane is its x/z plane, and it must be converted
-- explicitly (same file, "Game x/z horizontal convention must be converted
-- explicitly"). Which game axis points east or north, its sign, and how many
-- metres one game unit is are not known yet: they need a P01 game probe, and
-- unverified fields are rejected (handoff/evidence/recovered-early/
-- 24-phase-IV-gates.md, IV-A). So a game position converts only through a frame
-- built by `frame` from those probe facts, and every conversion without one is
-- refused. Each conversion rechecks the frame, including both axis tables.
-- Unreadable tables and tables with `__metatable = false` are refused. Only
-- stored fields count, so a missing coordinate is never read as zero.
--
-- Not known until the P01 probe: the game's east and north axes and their signs,
-- metres per game unit, the vertical axis (heights are out of scope here) and the
-- unit of every value the game reports.
--
-- Every function returns a result or `nil` plus a reason and never raises. The
-- module touches no game API, so it runs under Lua 5.1 and LuaJIT outside the
-- game. Loaded with `source()` it defines the global `BullShiftUnits`; loaded with
-- `dofile` it also returns the table.

local Units = {}

--- Each unit as its dimension and an exact ratio num/den to the SI unit of that dimension.
local UNITS = {
    m = { dimension = "length", num = 1, den = 1 },
    km = { dimension = "length", num = 1000, den = 1 },
    s = { dimension = "duration", num = 1, den = 1 },
    ms = { dimension = "duration", num = 1, den = 1000 },
    min = { dimension = "duration", num = 60, den = 1 },
    h = { dimension = "duration", num = 3600, den = 1 },
    ["m/s"] = { dimension = "speed", num = 1, den = 1 },
    ["km/h"] = { dimension = "speed", num = 1000, den = 3600 },
    kg = { dimension = "mass", num = 1, den = 1 },
    t = { dimension = "mass", num = 1000, den = 1 },
}

--- The game axes a frame may map to east or north, as the axis name and its sign.
local AXES = {
    x = { name = "x", sign = 1 },
    ["-x"] = { name = "x", sign = -1 },
    z = { name = "z", sign = 1 },
    ["-z"] = { name = "z", sign = -1 },
}

--- Keep matching frame axes equal while protecting the shared comparison rule from edits.
local AXIS_MT = { __metatable = "bullshift frame axis" }

function AXIS_MT.__eq(a, b)
    return getmetatable(a) == AXIS_MT.__metatable and getmetatable(b) == AXIS_MT.__metatable
        and rawequal(a.name, b.name) and rawequal(a.sign, b.sign)
end

local function copyAxis(axis)
    return setmetatable({ name = axis.name, sign = axis.sign }, AXIS_MT)
end

--- Private key that marks a table as a frame made by `frame`.
local FRAME = {}
local FACT_FIELDS = { "east", "north", "metresPerUnit", "source" }
local FRAME_FIELDS = { FRAME, "east", "north", "metresPerUnit", "source" }
local GAME_FIELDS = { "x", "z" }
local MAP_FIELDS = { "east", "north" }

--- Keep plain records as-is. Refuse __metatable = false and bypass __index on other records.
local function readRecord(value, fields)
    if type(value) ~= "table" then
        return nil
    end
    local mt = getmetatable(value)
    if mt == nil then
        return value
    end
    if mt == false then
        return nil
    end
    local record = {}
    for _, key in ipairs(fields) do -- bound: at most five fields
        record[key] = rawget(value, key)
    end
    return record
end

--- Report whether a value is a finite number.
local function isFinite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

--- Return the unit record for a name, or nil and the reason.
local function unitOf(name)
    local unit = UNITS[name]
    if unit == nil then
        if type(name) == "table" and getmetatable(name) ~= nil then
            return nil, "unit name must be a string"
        end
        return nil, "unit " .. tostring(name) .. " is unknown"
    end
    return unit
end

--- Return the dimension of a unit (length, duration, speed or mass), or nil and the reason.
function Units.dimension(name)
    local unit, problem = unitOf(name)
    if unit == nil then
        return nil, problem
    end
    return unit.dimension
end

--- Convert a finite number as a float from one unit to another unit of the same dimension.
-- Returns the converted value, or nil and the reason: a non-finite value, an unknown unit, units of two dimensions,
-- or a result too large for a double.
function Units.convert(value, from, to)
    if not isFinite(value) then
        return nil, "value must be a finite number"
    end
    value = value * 1.0
    local source, sourceProblem = unitOf(from)
    if source == nil then
        return nil, sourceProblem
    end
    local target, targetProblem = unitOf(to)
    if target == nil then
        return nil, targetProblem
    end
    if source.dimension ~= target.dimension then
        return nil, "cannot convert " .. from .. " (" .. source.dimension .. ") to " .. to .. " (" ..
            target.dimension .. ")"
    end
    if from == to then
        -- Skip the ratio so even the largest finite float comes back unchanged.
        return value
    end
    local num, den = source.num * target.den, source.den * target.num
    -- multiply first, so 36 km/h is exactly 10 m/s; divide first only when the product overflows
    local converted = value * num / den
    if not isFinite(converted) then
        converted = value / den * num
    end
    if not isFinite(converted) then
        return nil, tostring(value) .. " " .. from .. " is too large to express in " .. to
    end
    return converted
end

--- Read the scale as a float from validated facts or a frame.
local function scaleOf(frame)
    return frame.metresPerUnit * 1.0
end

--- Check the constraints common to probe facts and a frame at use.
local function factsProblem(facts, east, north)
    if east.name == north.name then
        return "frame east and north must use different game axes"
    end
    if not isFinite(facts.metresPerUnit) or facts.metresPerUnit <= 0 then
        return "frame metresPerUnit must be a finite number above zero"
    end
    if type(facts.source) ~= "string" or facts.source == "" then
        return "frame source must name the probe that verified it"
    end
    return nil
end

--- Build a game frame from probe facts { east = axis, north = axis, metresPerUnit = number, source = text }.
-- Each frame holds its own east and north axis tables and stores metresPerUnit as a float.
-- Frame axes compare equal when their names and signs match.
-- Choose different axes for east and north from "x", "-x", "z" and "-z". The scale must be finite and
-- above zero, and source must name the probe that verified the facts. Unreadable tables are refused.
-- Each conversion rechecks the frame at use. Returns the frame, or nil and the reason.
function Units.frame(facts)
    facts = readRecord(facts, FACT_FIELDS)
    if type(facts) ~= "table" then
        return nil, "frame facts must be a table"
    end
    local east, north = AXES[facts.east], AXES[facts.north]
    if east == nil or north == nil then
        return nil, "frame east and north must each be x, -x, z or -z"
    end
    local problem = factsProblem(facts, east, north)
    if problem ~= nil then
        return nil, problem
    end
    return {
        [FRAME] = true,
        east = copyAxis(east),
        north = copyAxis(north),
        metresPerUnit = scaleOf(facts),
        source = facts.source,
    }
end

--- Require stored axis fields so later reads cannot fall through to __index.
local function axisProblem(axis, field)
    if type(axis) ~= "table" or getmetatable(axis) == false then
        return "frame " .. field .. " must be a readable axis table"
    end
    local name, sign = rawget(axis, "name"), rawget(axis, "sign")
    if name ~= "x" and name ~= "z" then
        return "frame " .. field .. ".name must be x or z"
    end
    if sign ~= 1 and sign ~= -1 then
        return "frame " .. field .. ".sign must be 1 or -1"
    end
    return nil
end

--- Check the frame marker and all mutable fields before either conversion.
local function frameProblem(frame)
    if type(frame) ~= "table" or frame[FRAME] ~= true then
        return "game frame unknown: east and north axes, their signs and metres per unit need a P01 probe"
    end
    return axisProblem(frame.east, "east") or axisProblem(frame.north, "north")
        or factsProblem(frame, frame.east, frame.north)
end

--- Report why a converted position cannot be returned: nil when both coordinates are finite, else the reason.
local function scaledProblem(first, second, what)
    if not isFinite(first) or not isFinite(second) then
        return what .. " position is too large for a double at this frame's metres per unit"
    end
    return nil
end

--- Convert a game position { x = number, z = number } to a map position { east = m, north = m }.
-- Take the coordinates and scale as floats before applying the axis signs and scale.
-- Recheck the frame at use. Return the map position, or nil and the reason for an unreadable table,
-- a missing or invalid frame, a missing or non-finite coordinate, or a map position too large for a double.
function Units.toMap(frame, position)
    frame = readRecord(frame, FRAME_FIELDS)
    local problem = frameProblem(frame)
    if problem ~= nil then
        return nil, problem
    end
    position = readRecord(position, GAME_FIELDS)
    if type(position) ~= "table" or not isFinite(position.x) or not isFinite(position.z) then
        return nil, "game position must have finite x and z"
    end
    local scale = scaleOf(frame)
    local east = frame.east.sign * (position[frame.east.name] * 1.0) * scale
    local north = frame.north.sign * (position[frame.north.name] * 1.0) * scale
    local scaled = scaledProblem(east, north, "map")
    if scaled ~= nil then
        return nil, scaled
    end
    return { east = east, north = north }
end

--- Check that a value is a map position with finite east and north; nil when it is, else the reason.
local function mapProblem(position)
    if type(position) ~= "table" or not isFinite(position.east) or not isFinite(position.north) then
        return "map position must have finite east and north in metres"
    end
    return nil
end

--- Read both coordinates of a validated map position as floats.
local function mapCoordinates(position)
    return position.east * 1.0, position.north * 1.0
end

--- Convert a map position { east = m, north = m } back to a game position { x = number, z = number }.
-- Take the coordinates and scale as floats before applying the axis signs and scale.
-- Recheck the frame at use. Return the game position, or nil and the reason for an unreadable table,
-- a missing or invalid frame, a missing or non-finite coordinate, or a game position too large for a double.
function Units.toGame(frame, position)
    frame = readRecord(frame, FRAME_FIELDS)
    position = readRecord(position, MAP_FIELDS)
    local problem = frameProblem(frame) or mapProblem(position)
    if problem ~= nil then
        return nil, problem
    end
    local scale = scaleOf(frame)
    local east, north = mapCoordinates(position)
    east = frame.east.sign * east / scale
    north = frame.north.sign * north / scale
    local scaled = scaledProblem(east, north, "game")
    if scaled ~= nil then
        return nil, scaled
    end
    return { [frame.east.name] = east, [frame.north.name] = north }
end

--- Return the horizontal distance in metres between two map positions, or nil and the reason: a missing or
-- non-finite coordinate, or a distance too large for a double. The larger offset is factored out before squaring,
-- so offsets near 1e200 do not overflow and offsets near 1e-200 do not vanish.
-- Take both positions' coordinates as floats before subtracting them.
function Units.distance(a, b)
    a, b = readRecord(a, MAP_FIELDS), readRecord(b, MAP_FIELDS)
    local problem = mapProblem(a) or mapProblem(b)
    if problem ~= nil then
        return nil, problem
    end
    local aEast, aNorth = mapCoordinates(a)
    local bEast, bNorth = mapCoordinates(b)
    local dEast, dNorth = math.abs(bEast - aEast), math.abs(bNorth - aNorth)
    local larger, smaller = math.max(dEast, dNorth), math.min(dEast, dNorth)
    if larger == 0 then
        return 0
    end
    local ratio = smaller / larger
    local distance = larger * math.sqrt(1 + ratio * ratio)
    if not isFinite(distance) then
        return nil, "the distance between the map positions is too large for a double"
    end
    return distance
end

BullShiftUnits = Units
return Units

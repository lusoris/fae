-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Unit and position conventions for the fae mod (work package P04, issue 144).
--
-- Quantities use SI units: lengths in metres, durations in seconds, speeds in
-- metres per second, masses in kilograms (handoff/evidence/recovered-early/
-- 03-architecture.md, "Typed SI units"). `convert` changes a value between two
-- units of one dimension and refuses any other pair. Each unit is stored as an
-- exact ratio to its SI unit, so 36 km/h converts to exactly 10 m/s.
--
-- Positions on the map are horizontal and in metres: `{ east = <m>, north = <m> }`.
-- The game's horizontal plane is its x/z plane, and it must be converted
-- explicitly (same file, "Game x/z horizontal convention must be converted
-- explicitly"). Which game axis points east or north, its sign, and how many
-- metres one game unit is are not known yet: they need a P01 game probe, and
-- unverified fields are rejected (handoff/evidence/recovered-early/
-- 24-phase-IV-gates.md, IV-A). So a game position converts only through a frame
-- built by `frame` from those probe facts, and every conversion without one is
-- refused. Unknown is never read as zero: a missing coordinate is refused.
--
-- Not known until the P01 probe: the game's east and north axes and their signs,
-- metres per game unit, the vertical axis (heights are out of scope here) and the
-- unit of every value the game reports.
--
-- Every function returns a result or `nil` plus a reason and never raises. The
-- module touches no game API, so it runs under Lua 5.1 and LuaJIT outside the
-- game. Loaded with `source()` it defines the global `FaeUnits`; loaded with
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

--- Private key that marks a table as a frame made by `frame`.
local FRAME = {}

--- Report whether a value is a finite number.
local function isFinite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

--- Return the unit record for a name, or nil and the reason.
local function unitOf(name)
    local unit = UNITS[name]
    if unit == nil then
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

--- Convert a finite number from one unit to another unit of the same dimension.
-- Returns the converted value, or nil and the reason: a non-finite value, an unknown unit, or units of two dimensions.
function Units.convert(value, from, to)
    if not isFinite(value) then
        return nil, "value must be a finite number"
    end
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
    return value * source.num * target.den / (source.den * target.num)
end

--- Build a game frame from probe facts: { east = axis, north = axis, metresPerUnit = number, source = text }.
-- east and north are "x", "-x", "z" or "-z" and must use different axes; metresPerUnit is finite and above zero;
-- source names the probe that verified them. Returns the frame, or nil and the reason.
function Units.frame(facts)
    if type(facts) ~= "table" then
        return nil, "frame facts must be a table"
    end
    local east, north = AXES[facts.east], AXES[facts.north]
    if east == nil or north == nil then
        return nil, "frame east and north must each be x, -x, z or -z"
    end
    if east.name == north.name then
        return nil, "frame east and north must use different game axes"
    end
    if not isFinite(facts.metresPerUnit) or facts.metresPerUnit <= 0 then
        return nil, "frame metresPerUnit must be a finite number above zero"
    end
    if type(facts.source) ~= "string" or facts.source == "" then
        return nil, "frame source must name the probe that verified it"
    end
    return { [FRAME] = true, east = east, north = north, metresPerUnit = facts.metresPerUnit, source = facts.source }
end

--- Check that a value is a frame made by `frame`; nil when it is, else the reason.
local function frameProblem(frame)
    if type(frame) ~= "table" or frame[FRAME] ~= true then
        return "game frame unknown: east and north axes, their signs and metres per unit need a P01 probe"
    end
    return nil
end

--- Convert a game position { x = number, z = number } to a map position { east = m, north = m }.
-- Returns the map position, or nil and the reason (no frame, or a missing or non-finite coordinate).
function Units.toMap(frame, position)
    local problem = frameProblem(frame)
    if problem ~= nil then
        return nil, problem
    end
    if type(position) ~= "table" or not isFinite(position.x) or not isFinite(position.z) then
        return nil, "game position must have finite x and z"
    end
    local scale = frame.metresPerUnit
    return {
        east = frame.east.sign * position[frame.east.name] * scale,
        north = frame.north.sign * position[frame.north.name] * scale,
    }
end

--- Check that a value is a map position with finite east and north; nil when it is, else the reason.
local function mapProblem(position)
    if type(position) ~= "table" or not isFinite(position.east) or not isFinite(position.north) then
        return "map position must have finite east and north in metres"
    end
    return nil
end

--- Convert a map position { east = m, north = m } back to a game position { x = number, z = number }.
-- Returns the game position, or nil and the reason (no frame, or a missing or non-finite coordinate).
function Units.toGame(frame, position)
    local problem = frameProblem(frame) or mapProblem(position)
    if problem ~= nil then
        return nil, problem
    end
    local scale = frame.metresPerUnit
    return {
        [frame.east.name] = frame.east.sign * position.east / scale,
        [frame.north.name] = frame.north.sign * position.north / scale,
    }
end

--- Return the horizontal distance in metres between two map positions, or nil and the reason.
function Units.distance(a, b)
    local problem = mapProblem(a) or mapProblem(b)
    if problem ~= nil then
        return nil, problem
    end
    local dEast, dNorth = b.east - a.east, b.north - a.north
    return math.sqrt(dEast * dEast + dNorth * dNorth)
end

FaeUnits = Units
return Units

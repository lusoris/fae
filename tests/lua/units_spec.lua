-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/fae/Units.lua, run outside the game.
-- usage: lua5.1 units_spec.lua <path to Units.lua>
-- Output and exit status come from tests/lua/spec_harness.lua. The frames below are spec fixtures, not claims about
-- the game: its axes and scale stay unknown until a P01 probe.

local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused
local Units = dofile(arg[1])

--- A spec fixture frame: east = +x, north = -z, one game unit = 1 metre.
local function fixtureFrame(overrides)
    local facts = { east = "x", north = "-z", metresPerUnit = 1, source = "spec fixture" }
    for key, value in pairs(overrides or {}) do -- bound: override keys
        facts[key] = value
    end
    return assert(Units.frame(facts))
end

--- Expect each row { value, from, to, expected } to convert to exactly the expected value.
local function expectConversions(rows)
    for _, row in ipairs(rows) do -- bound: rows given
        expectEqual(Units.convert(row[1], row[2], row[3]), row[4], row[2] .. " to " .. row[3])
    end
end

case("Units refuses unreadable tables", function()
    local facts = { east = "x", north = "-z", metresPerUnit = 1, source = "spec fixture" }
    local frame = fixtureFrame()
    local game, point = { x = 1, z = 2 }, { east = 1, north = -2 }
    local hidden = { __metatable = false }
    Spec.expectTableRefusals(Units, {
        dimension = { tables = {}, "m" },
        convert = { tables = {}, 1, "km", "m" },
        frame = { tables = { 1 }, facts },
        toMap = { tables = { 1, 2 }, frame, game },
        toGame = { tables = { 1, 2 }, frame, point },
        distance = { tables = { 1, 2 }, point, point },
    }, {
        [facts] = setmetatable({ east = "x", north = "-z", metresPerUnit = 1, source = "spec fixture" }, hidden),
        [frame] = setmetatable(fixtureFrame(), hidden),
        [game] = setmetatable({ x = 1, z = 2 }, hidden),
        [point] = setmetatable({ east = 1, north = -2 }, hidden),
    })
    local bad = setmetatable({}, { __tostring = function() error("unit name") end })
    expectRefused("unit", Units.dimension(bad))
    expectRefused("unit", Units.convert(1, "m", bad))
end)

case("both conversions refuse invalid frame edits", function()
    local unreadable = setmetatable({}, { __index = function() error("axis field") end })
    local hidden = setmetatable({ name = "z", sign = -1 }, { __metatable = false })
    local edits = {
        { "east.name", function(f) f.east.name = "q" end },
        { "north.name", function(f) f.north.name = "q" end },
        { "east and north", function(f) f.north.name = "x" end },
        { "east.sign", function(f) f.east.sign = 0 end },
        { "north.sign", function(f) f.north.sign = 2 end },
        { "east", function(f) f.east = nil end },
        { "north", function(f) f.north = false end },
        { "east", function(f) f.east = unreadable end },
        { "north", function(f) f.north = hidden end },
        { "metresPerUnit", function(f) f.metresPerUnit = "big" end },
        { "metresPerUnit", function(f) f.metresPerUnit = 0 end },
        { "metresPerUnit", function(f) f.metresPerUnit = -1 end },
        { "metresPerUnit", function(f) f.metresPerUnit = math.huge end },
        { "metresPerUnit", function(f) f.metresPerUnit = 0 / 0 end },
        { "source", function(f) f.source = "" end },
        { "source", function(f) f.source = 1 end },
    }
    for _, edit in ipairs(edits) do -- bound: frame edits above
        local frame = fixtureFrame()
        edit[2](frame)
        expectRefused(edit[1], Units.toMap(frame, { x = 1, z = 2 }))
        expectRefused(edit[1], Units.toGame(frame, { east = 1, north = 2 }))
    end

    local frame = setmetatable(fixtureFrame(), {})
    frame.east.name, frame.north.name, frame.metresPerUnit = "z", "x", 2
    local map = assert(Units.toMap(frame, { x = 1, z = 2 }))
    expectEqual(map.east, 4, "edited east")
    expectEqual(map.north, -2, "edited north")
    local game = assert(Units.toGame(frame, map))
    expectEqual(game.x, 1, "edited x")
    expectEqual(game.z, 2, "edited z")
end)

case("Units integer limits match float inputs", function()
    local facts = { east = "-x", north = "-z", metresPerUnit = 2, source = "spec fixture" }
    local frame = fixtureFrame(facts)
    -- Keep the other operand integral so subtracting the minimum integer would wrap.
    local offset = 4611686018427387904
    local point = { east = offset, north = offset }
    local other = { east = offset, north = offset }
    Spec.expectIntegerLimits(Units, {
        dimension = { args = { "m" }, numbers = {} },
        convert = { args = { 1, "km", "m" }, numbers = { 1 } },
        frame = { args = { facts }, numbers = { { 1, "metresPerUnit" } }, result = "table" },
        toMap = { args = { frame, { x = 3, z = 4 } }, result = "table",
            numbers = { { 1, "metresPerUnit" }, { 2, "x" }, { 2, "z" } } },
        toGame = { args = { frame, point }, result = "table",
            numbers = { { 1, "metresPerUnit" }, { 2, "east" }, { 2, "north" } } },
        distance = { args = { point, other }, numbers = {
            { 1, "east" }, { 1, "north" }, { 2, "east" }, { 2, "north" },
        } },
    })
end)

case("large whole kilometres convert without wrapping", function()
    expectEqual(Units.convert(10000000000000000, "km", "m"), 1e19, "metres")
    local metres, reason = Units.convert(9223372036854775807, "km", "m")
    if metres == nil then
        expectRefused("", metres, reason)
    else
        assert(metres > 0 and metres < math.huge, "expected positive finite metres")
    end
end)

case("each unit converts to its SI unit exactly", function()
    expectConversions({ { 1, "km", "m", 1000 }, { 1500, "ms", "s", 1.5 }, { 2, "min", "s", 120 },
        { 1, "h", "s", 3600 }, { 36, "km/h", "m/s", 10 }, { 2.5, "t", "kg", 2500 } })
end)

case("each SI unit converts back to the other unit exactly", function()
    expectConversions({ { 1000, "m", "km", 1 }, { 1.5, "s", "ms", 1500 }, { 120, "s", "min", 2 },
        { 7200, "s", "h", 2 }, { 10, "m/s", "km/h", 36 }, { 2500, "kg", "t", 2.5 } })
end)

case("a unit converted to itself keeps the value, including zero and negative values", function()
    expectEqual(Units.convert(0, "m", "m"), 0, "zero")
    expectEqual(Units.convert(-12.5, "km/h", "km/h"), -12.5, "negative")
    expectEqual(Units.convert(-3, "km", "m"), -3000, "negative length")
end)

case("a unit converted to itself keeps even the largest double unchanged", function()
    expectEqual(Units.convert(1.7976931348623157e308, "km", "km"), 1.7976931348623157e308, "largest km")
    expectEqual(Units.convert(-1.7976931348623157e308, "h", "h"), -1.7976931348623157e308, "most negative h")
end)

case("convert divides first when multiplying first would overflow", function()
    local hours = Units.convert(1e308, "min", "h")
    local want = 1e308 / 60
    expectEqual(type(hours), "number", "finite result")
    expectEqual(math.abs(hours - want) <= want * 1e-15, true, "1e308 min in h within rounding")
    expectEqual(Units.convert(36, "km/h", "m/s"), 10, "small values still multiply first")
end)

case("convert refuses a result too large for a double", function()
    expectRefused("1e+308 km is too large to express in m", Units.convert(1e308, "km", "m"))
    expectRefused("is too large to express in min", Units.convert(-1e308, "h", "min"))
end)

case("dimension names each unit's dimension", function()
    expectEqual(Units.dimension("km"), "length", "km")
    expectEqual(Units.dimension("ms"), "duration", "ms")
    expectEqual(Units.dimension("km/h"), "speed", "km/h")
    expectEqual(Units.dimension("t"), "mass", "t")
    expectRefused("unit ft is unknown", Units.dimension("ft"))
end)

case("convert refuses units of two dimensions and names both", function()
    expectRefused("cannot convert m (length) to s (duration)", Units.convert(1, "m", "s"))
    expectRefused("cannot convert km/h (speed) to km (length)", Units.convert(1, "km/h", "km"))
    expectRefused("cannot convert t (mass) to min (duration)", Units.convert(1, "t", "min"))
end)

case("convert refuses an unknown or missing unit by name", function()
    expectRefused("unit mph is unknown", Units.convert(1, "mph", "m/s"))
    expectRefused("unit nil is unknown", Units.convert(1, "m", nil))
    expectRefused("unit M is unknown", Units.convert(1, "M", "m"))
end)

case("convert refuses NaN, infinite, missing and text values", function()
    for _, bad in ipairs({ 0 / 0, math.huge, -math.huge, "1" }) do -- bound: four values
        expectRefused("value must be a finite number", Units.convert(bad, "m", "km"))
    end
    expectRefused("value must be a finite number", Units.convert(nil, "m", "km"))
end)

case("toMap maps game x/z to east and north through the frame", function()
    local map = assert(Units.toMap(fixtureFrame(), { x = 120, z = -40 }))
    expectEqual(map.east, 120, "east")
    expectEqual(map.north, 40, "north")
end)

case("toMap applies the frame's scale and axis choice", function()
    local frame = fixtureFrame({ east = "-z", north = "x", metresPerUnit = 2 })
    local map = assert(Units.toMap(frame, { x = 5, z = 7 }))
    expectEqual(map.east, -14, "east")
    expectEqual(map.north, 10, "north")
end)

case("toGame inverts toMap", function()
    for _, facts in ipairs({ {}, { east = "-z", north = "x", metresPerUnit = 2 },
        { east = "z", north = "-x", metresPerUnit = 0.5 } }) do -- bound: three frames
        local frame = fixtureFrame(facts)
        local game = assert(Units.toGame(frame, assert(Units.toMap(frame, { x = 12, z = -30 }))))
        expectEqual(game.x, 12, "x")
        expectEqual(game.z, -30, "z")
    end
end)

case("a position too large for a double at the frame's scale is refused in both directions", function()
    local huge = fixtureFrame({ metresPerUnit = 1e300 })
    expectRefused("map position is too large for a double", Units.toMap(huge, { x = 1e10, z = 0 }))
    expectRefused("map position is too large for a double", Units.toMap(huge, { x = 0, z = 1e10 }))
    local tiny = fixtureFrame({ metresPerUnit = 1e-300 })
    expectRefused("game position is too large for a double", Units.toGame(tiny, { east = 1e10, north = 0 }))
    expectRefused("game position is too large for a double", Units.toGame(tiny, { east = 0, north = 1e10 }))
    expectEqual(assert(Units.toMap(huge, { x = 1, z = 0 })).east, 1e300, "representable map position kept")
    expectEqual(assert(Units.toGame(tiny, { east = 1e-290, north = 0 })).x, 1e10, "representable game position kept")
end)

case("without a probe frame every position conversion is refused", function()
    expectRefused("game frame unknown", Units.toMap(nil, { x = 1, z = 2 }))
    expectRefused("game frame unknown", Units.toGame(nil, { east = 1, north = 2 }))
    expectRefused("game frame unknown", Units.toMap({ east = "x", north = "z", metresPerUnit = 1 }, { x = 1, z = 2 }))
end)

case("a missing coordinate is refused, never read as zero", function()
    local frame = fixtureFrame()
    expectRefused("finite x and z", Units.toMap(frame, { x = 1 }))
    expectRefused("finite x and z", Units.toMap(frame, { z = 1 }))
    expectRefused("finite x and z", Units.toMap(frame, { x = 0 / 0, z = 1 }))
    expectRefused("finite east and north", Units.toGame(frame, { east = 1 }))
    expectRefused("finite east and north", Units.toGame(frame, "1,2"))
end)

case("frame refuses unknown axes and two choices on one axis", function()
    expectRefused("must each be x, -x, z or -z",
        Units.frame({ east = "y", north = "z", metresPerUnit = 1, source = "p" }))
    expectRefused("must each be x, -x, z or -z", Units.frame({ east = "x", metresPerUnit = 1, source = "p" }))
    expectRefused("different game axes", Units.frame({ east = "x", north = "-x", metresPerUnit = 1, source = "p" }))
    expectRefused("different game axes", Units.frame({ east = "-z", north = "z", metresPerUnit = 1, source = "p" }))
end)

case("frame refuses a zero, negative or non-finite scale and keeps the smallest positive one", function()
    for _, bad in ipairs({ 0, -1, 0 / 0, math.huge, "1" }) do -- bound: five values
        expectRefused("metresPerUnit must be a finite number above zero",
            Units.frame({ east = "x", north = "z", metresPerUnit = bad, source = "p" }))
    end
    local tiny = assert(Units.frame({ east = "x", north = "z", metresPerUnit = 1e-300, source = "p" }))
    expectEqual(tiny.metresPerUnit, 1e-300, "smallest positive scale")
end)

case("frame refuses facts without a probe source and a non-table", function()
    expectRefused("source must name the probe", Units.frame({ east = "x", north = "z", metresPerUnit = 1 }))
    expectRefused("source must name the probe",
        Units.frame({ east = "x", north = "z", metresPerUnit = 1, source = "" }))
    expectRefused("frame facts must be a table", Units.frame(nil))
    expectEqual(fixtureFrame().source, "spec fixture", "source kept")
end)

case("distance is the horizontal distance in metres", function()
    expectEqual(Units.distance({ east = 0, north = 0 }, { east = 300, north = 400 }), 500, "3-4-5")
    expectEqual(Units.distance({ east = -5, north = 2 }, { east = -5, north = 2 }), 0, "same point")
    expectRefused("finite east and north", Units.distance({ east = 0, north = 0 }, { east = 1 }))
    expectRefused("finite east and north", Units.distance(nil, { east = 1, north = 1 }))
end)

case("distance neither overflows nor vanishes when the offsets are representable", function()
    expectEqual(Units.distance({ east = 0, north = 0 }, { east = 1e200, north = 0 }), 1e200, "large offset")
    expectEqual(Units.distance({ east = 0, north = 0 }, { east = 0, north = -1e-200 }), 1e-200, "small offset")
    expectEqual(Units.distance({ east = 1e-200, north = 0 }, { east = 1e-200, north = 0 }), 0, "same small point")
end)

case("distance refuses a distance too large for a double", function()
    expectRefused("too large for a double", Units.distance({ east = -1e308, north = 0 }, { east = 1e308, north = 0 }))
    expectRefused("too large for a double",
        Units.distance({ east = 0, north = 0 }, { east = 1.5e308, north = 1.5e308 }))
end)

case("no function raises on bad input", function()
    for _, call in ipairs({
        function() return Units.convert({}, {}, {}) end,
        function() return Units.dimension({}) end,
        function() return Units.frame({ east = {}, north = 1 }) end,
        function() return Units.toMap(42, 42) end,
        function() return Units.toGame("frame", nil) end,
        function() return Units.distance(1, 2) end,
    }) do -- bound: six calls
        local ok, message = pcall(call)
        expectEqual(ok, true, "pcall " .. tostring(message))
    end
end)

case("loading defines the global the game's source() relies on", function()
    expectEqual(FaeUnits, Units, "global")
end)

case("editing the axes of one frame leaves other frames unchanged", function()
    local facts = { east = "x", north = "z", metresPerUnit = 2, source = "spec fixture" }
    local a, b = assert(Units.frame(facts)), assert(Units.frame(facts))
    local game, map = { x = 10, z = 20 }, { east = 6, north = 14 }
    local expectedMap = assert(Units.toMap(b, game))
    local expectedGame = assert(Units.toGame(b, map))

    a.east.sign, a.east.name = -1, "z"
    a.north.sign, a.north.name = -1, "x"

    local function expectUnchanged(frame, label)
        local mapped = assert(Units.toMap(frame, game))
        local decoded = assert(Units.toGame(frame, map))
        expectEqual(mapped.east, expectedMap.east, label .. " east")
        expectEqual(mapped.north, expectedMap.north, label .. " north")
        expectEqual(decoded.x, expectedGame.x, label .. " x")
        expectEqual(decoded.z, expectedGame.z, label .. " z")
    end
    expectUnchanged(b, "existing frame")
    local rebuilt = assert(Units.frame(facts))
    expectUnchanged(rebuilt, "rebuilt frame")
    expectEqual(rawequal(b.east, rebuilt.east), false, "distinct east tables")
    expectEqual(rawequal(b.north, rebuilt.north), false, "distinct north tables")
    expectEqual(b.east, rebuilt.east, "matching axes")
    expectEqual(a.east == b.north, false, "opposite signs")
    expectEqual(a.east == a.north, false, "different names")
end)

Spec.run()

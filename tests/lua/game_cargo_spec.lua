-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Specification of lua/bullshift/GameCargo.lua against read-only game stand-ins.
-- Usage: lua5.1 game_cargo_spec.lua <path to GameCargo.lua>
-- Output and exit status come from tests/lua/spec_harness.lua.

local Spec = dofile((string.match(arg[0], "^(.*)[/\\]") or ".") .. "/spec_harness.lua")
local case, expectEqual, expectRefused = Spec.case, Spec.expectEqual, Spec.expectRefused
local Cargo = dofile(arg[1])

--- Keep every field behind the proxy so even writes to existing fields raise. Check self on every method.
local function object(fields)
    local proxy = {}
    return setmetatable(proxy, {
        __newindex = function() error("write to game object") end,
        __index = function(_, key)
            local value = fields[key]
            if type(value) ~= "function" then
                return value
            end
            return function(self, ...)
                assert(self == proxy, "wrong self for " .. key)
                return value(...)
            end
        end,
    })
end

local function constant(value)
    return function() return value end
end

local function broken()
    error("game method raised")
end

local WHEAT, OATS, UNKNOWN = 3, 5, 0
local names = { [WHEAT] = "WHEAT", [OATS] = "OATS" }
local manager = object({
    getFillTypeByIndex = function(index)
        if names[index] then
            return object({ name = names[index], title = "shown title" })
        end
    end,
    getFillTypeIndexByName = function(name)
        if name == "WHEAT" then
            return WHEAT
        end
        return UNKNOWN
    end,
})

local function game(loading, unloading)
    return object({
        storageSystem = object({
            getLoadingStations = constant(loading or {}),
            getUnloadingStations = constant(unloading or {}),
        }),
        fillTypeManager = manager,
        unknownFillType = UNKNOWN,
    })
end

local function silo(name, id, x, z)
    return object({
        getName = constant(name),
        owningPlaceable = id and object({ getUniqueId = constant(id) }),
        supportedFillTypes = { [WHEAT] = true },
        getAITargetPositionAndDirection = function(index)
            expectEqual(index, WHEAT, "target fill type")
            return x, z, 0, 1, object({})
        end,
    })
end

local function market()
    return object({
        getName = constant("Market"),
        isSellingPoint = true,
        acceptedFillTypes = { [OATS] = true, [UNKNOWN] = true },
        supportedFillTypes = { [WHEAT] = true },
        getAITargetPositionAndDirection = function(index)
            if index == OATS then
                return 9.5, 0
            end
        end,
    })
end

case("two silos and a selling point expose engine names and optional targets", function()
    local a, b = silo("North", "a", 0, -2.5), silo("South", nil)
    local source = game({ north = a, south = b }, { [99] = market() })
    local result, skipped = Cargo.stations(source)
    expectEqual(#skipped, 0, "skipped")
    expectEqual(#result.loading, 2, "silos")
    expectEqual(#result.unloading, 1, "buyers")
    local north, south, buyer = result.loading[1], result.loading[2], result.unloading[1]
    expectEqual(north.id, "a", "placeable id")
    expectEqual(north.x, 0, "x")
    expectEqual(north.z, -2.5, "z")
    expectEqual(north.sells, false, "silo")
    expectEqual(south.id, nil, "no owner")
    expectEqual(south.x, nil, "no target x")
    expectEqual(south.z, nil, "no target z")
    expectEqual(buyer.sells, true, "sale")
    expectEqual(buyer.cargo.WHEAT, true, "supported")
    expectEqual(buyer.cargo.OATS, true, "accepted")
    expectEqual(buyer.cargo["shown title"], nil, "display name")
    expectEqual(buyer.x, 9.5, "second fill type has a target")
    expectEqual(buyer.z, 0, "target z")
    north.cargo.WHEAT = false
    north.name = "Changed copy"
    local fresh = Cargo.stations(source).loading[1]
    expectEqual(fresh.name, "North", "independent name")
    expectEqual(fresh.cargo.WHEAT, true, "independent set")
end)

case("station order by name id x z survives shuffled enumeration", function()
    local a, b = silo("A", "z"), silo("B", "")
    local c, d, e = silo("B", "a", 0, 9), silo("B", "a", 1, -3), silo("B", "a", 1, 2)
    local f, g = silo("B", "a"), silo("B", "b", -1, 9)
    for _, list in ipairs({ { g, e, c, d, a, b, f }, { d, b, f, a, c, g, e } }) do -- bound: two shuffles
        local items = Cargo.stations(game(list)).loading
        expectEqual(#items, 7, "count")
        expectEqual(items[1].name, "A", "name first")
        expectEqual(items[2].id, nil, "empty id")
        expectEqual(items[3].x, nil, "absent target")
        expectEqual(items[4].x, 0, "lower x")
        expectEqual(items[5].z, -3, "lower z")
        expectEqual(items[6].z, 2, "higher z")
        expectEqual(items[7].id, "b", "id before x")
    end
end)

case("stations tied on name id and target keep their order across shuffles", function()
    local function tied(index, sells)
        return object({
            getName = constant("Depot"),
            isSellingPoint = sells,
            supportedFillTypes = { [index] = true },
            getAITargetPositionAndDirection = constant(nil),
        })
    end
    local a, b, c = tied(WHEAT, false), tied(OATS, false), tied(WHEAT, true)
    local first = Cargo.stations(game({}, { a, b, c })).unloading
    local second = Cargo.stations(game({}, { c, a, b })).unloading
    expectEqual(#first, 3, "all stations kept")
    for i = 1, 3 do -- bound: three tied stations
        expectEqual(first[i].sells, second[i].sells, "sale")
        expectEqual(first[i].cargo.WHEAT, second[i].cargo.WHEAT, "wheat")
    end
end)

case("bad stations are reported separately and good stations survive", function()
    local bad = object({ getName = broken })
    local badTarget = silo("Bad", "b", 1, math.huge)
    local list = { bad, silo(false), badTarget, silo("Good", "g"), object({ getName = 1 }) }
    local result, skipped = Cargo.stations(game(list, { market() }))
    expectEqual(#result.loading, 1, "good silo")
    expectEqual(result.loading[1].name, "Good", "kept")
    expectEqual(#result.unloading, 1, "other kind")
    expectEqual(#skipped, 4, "refusals")
    for _, item in ipairs(skipped) do -- bound: four refusals
        assert(string.find(item.what, "loading", 1, true))
        assert(type(item.reason) == "string" and item.reason ~= "")
    end
end)

case("missing storage system and throwing table reads stay inside the adapter", function()
    local result, skipped = Cargo.stations(object({}))
    expectEqual(#result.loading + #result.unloading, 0, "no stations")
    expectEqual(#skipped, 2, "both kinds")
    expectRefused("getLoadingStations", Cargo.find({}, "loading", "a"))
    local unreadable = setmetatable({}, { __index = function() error(object({})) end })
    result, skipped = Cargo.stations(game({ unreadable, silo("Good") }))
    expectEqual(#result.loading, 1, "good station")
    expectEqual(skipped[1].reason, "game read failed", "plain failure")
    expectRefused("game read failed", Cargo.stock(unreadable, WHEAT))
    expectRefused("game read failed", Cargo.carried(unreadable, game()))
    expectRefused("game read failed", Cargo.fillType(unreadable, "WHEAT"))
end)

case("find returns the raw station by kind and id only", function()
    local a, b = silo("Same", "a"), silo("Same", "a")
    local source = game({ silo("Other", "b"), a }, { b })
    expectEqual(Cargo.find(source, "loading", "a"), a, "loading")
    expectEqual(Cargo.find(source, "unloading", "a"), b, "unloading")
    expectRefused("not found", Cargo.find(source, "unloading", "b"))
    expectRefused("kind", Cargo.find(source, "other", "a"))
    expectRefused("id", Cargo.find(source, "loading", nil))
end)

case("unusable placeable ids leave stations anonymous", function()
    local function anonymous(method)
        return object({
            getName = constant("Silo"),
            owningPlaceable = object({ getUniqueId = method }),
            getAITargetPositionAndDirection = constant(nil),
        })
    end
    local source = game({ anonymous(false), anonymous(constant(12)), anonymous(constant("")) })
    local result, skipped = Cargo.stations(source)
    expectEqual(#skipped, 0, "unusable ids")
    expectEqual(#result.loading, 3, "anonymous stations")
    for _, item in ipairs(result.loading) do -- bound: three stations
        expectEqual(item.id, nil, "id")
    end
end)

local function copies(count, value)
    local list = {}
    for i = 1, count do -- bound: at most 5001 fixture entries
        list[i] = value
    end
    return list
end

case("station cap applies per kind before returning a list or match", function()
    local a = silo("A", "a")
    local source = game(copies(5000, a), copies(5001, a))
    local result, skipped = Cargo.stations(source)
    expectEqual(#result.loading, 5000, "at limit")
    expectEqual(#result.unloading, 0, "no partial list")
    expectEqual(#skipped, 1, "oversized kind")
    expectRefused("too many", Cargo.find(source, "unloading", "a"))
end)

local function store(level)
    return object({ getFillLevel = function(index)
        expectEqual(index, WHEAT, "stock fill type")
        return level
    end })
end

case("stock counts shared storage once and prefers a storage key to its value", function()
    local a, b = store(12.5), store(6)
    local station = object({ sourceStorages = { [a] = store(99), a }, targetStorages = { [a] = true, b } })
    expectEqual(Cargo.stock(station, WHEAT), 18.5, "combined")
    expectEqual(Cargo.stock(object({ targetStorages = { [b] = true } }), WHEAT), 6, "unloading")
    expectEqual(Cargo.stock(object({ sourceStorages = { store(0) } }), WHEAT), 0, "empty storage")
end)

case("selling points absent storages and failed stock readings give no total", function()
    local seller = object({ isSellingPoint = true, targetStorages = { store(9) } })
    expectRefused("selling point", Cargo.stock(seller, WHEAT))
    expectRefused("no storages", Cargo.stock(object({}), WHEAT))
    expectRefused("no storages", Cargo.stock(object({ sourceStorages = {} }), WHEAT))
    expectRefused("storage level", Cargo.stock(object({ targetStorages = { store(1), store("4") } }), WHEAT))
    local bad = object({ getFillLevel = broken })
    expectRefused("raised", Cargo.stock(object({ sourceStorages = { bad } }), WHEAT))
end)

local function tractor(children)
    local root = object({ getUniqueId = constant("tractor"), getChildVehicles = constant(children) })
    children[#children + 1] = root
    return root
end

local function trailer(units, id, discharge, supports)
    return object({
        getUniqueId = constant(id or "trailer"),
        getDischargeState = discharge,
        getFillUnits = constant(units),
        getFillUnitSupportsFillType = supports,
        getFillUnitFillLevel = function(i)
            if units[i].raises then
                broken()
            end
            return units[i][1]
        end,
        getFillUnitFillType = function(i) return units[i][2] end,
        getFillUnitFreeCapacity = function(i, index)
            expectEqual(index, units[i].takes or units[i][2], "free capacity fill type")
            return units[i][3]
        end,
    })
end

--- Answer getFillUnitSupportsFillType like the game: true for the unit's `takes` cargo, else false.
local function takes(units)
    return function(i, index) return units[i].takes == index end
end

case("clearance takes width and height from different trailers without an agent", function()
    local wide = object({ size = { width = 5, height = 2 } })
    local tall = object({ size = { width = 2, height = 6 } })
    local children = { wide, tall, object({}) }
    local root = object({ getChildVehicles = constant(children), size = { width = 3, height = 4 } })
    local size = assert(Cargo.vehicleSize(root, 2))
    expectEqual(size.width, 10, "widest trailer scaled")
    expectEqual(size.height, 12, "tallest trailer scaled")
    children[1] = root
    size = assert(Cargo.vehicleSize(root, 1))
    expectEqual(size.width, 3, "tractor wider than tall trailer")
    expectEqual(size.height, 6, "tall trailer")
    children[1], children[2] = wide, nil
    expectRefused("gap in vehicles", Cargo.vehicleSize(root, 1))
    children[3] = nil
    size = assert(Cargo.vehicleSize(root, 1))
    expectEqual(size.width, 5, "wide trailer")
    expectEqual(size.height, 4, "tractor omitted from list")
end)

case("agent dimensions supplement the chain and can be absent", function()
    local children = { { size = { width = 4, height = 5 } } }
    local root = { getChildVehicles = constant(children) }
    root.getAIAgentSize = function() return 6, 12, 0, 0, 3 end
    local size = assert(Cargo.vehicleSize(root, 1))
    expectEqual(size.width, 6, "agent wider")
    expectEqual(size.height, 5, "trailer taller")
    root.getAIAgentSize = function() return 2, 12, 0, 0, 7 end
    size = assert(Cargo.vehicleSize(root, 1))
    expectEqual(size.width, 4, "trailer wider")
    expectEqual(size.height, 7, "agent taller")
    root.getAIAgentSize = constant(nil)
    expectEqual(assert(Cargo.vehicleSize(root, 1)).height, 5, "nil agent result")
    children[1].size = nil
    local missing, reason = Cargo.vehicleSize(root, 1)
    expectEqual(missing, nil, "no size")
    expectEqual(reason, nil, "no failure")
end)

case("invalid member dimensions refuse the entire clearance reading", function()
    local size = { width = 2, height = 3 }
    local root = { size = { width = 4, height = 5 }, getChildVehicles = constant({ { size = size } }),
        getAIAgentSize = function() return 4, 12, 1, 2, 5 end }
    for _, bad in ipairs({ "2", 0 / 0, math.huge, 0, -1 }) do -- bound: five invalid values
        size.width, size.height = bad, 3
        expectRefused("vehicle", Cargo.vehicleSize(root, 1))
        size.width, size.height = 2, bad
        expectRefused("vehicle", Cargo.vehicleSize(root, 1))
    end
    size.height = nil
    expectRefused("vehicle", Cargo.vehicleSize(root, 1))
end)

case("clearance refuses a chain over the vehicle limit even with an agent", function()
    local children = copies(199, {})
    local root = { getChildVehicles = constant(children), getAIAgentSize = function() return 3, 12, 1, 2, 4 end }
    children[200] = root
    expectEqual(assert(Cargo.vehicleSize(root, 1)).width, 3, "agent alone at limit")
    children[201] = {}
    expectRefused("too many vehicles", Cargo.vehicleSize(root, 1))
    children[201], children[200] = nil, {}
    expectRefused("too many vehicles", Cargo.vehicleSize(root, 1))
end)

case("tractor and two trailers count each vehicle once and skip pallets without units", function()
    local a = trailer({ { 3000, WHEAT, 100 }, { 42, OATS, 7 } })
    local b = trailer({ { 2500.5, WHEAT, 25.25 } })
    local root = tractor({ a, b, a, object({ getUniqueId = constant("pallet") }) })
    local result = assert(Cargo.carried(root, game()))
    expectEqual(result.carrier, "tractor", "root id")
    expectEqual(result.byCargo.WHEAT, 5500.5, "wheat")
    expectEqual(result.byCargo.OATS, 42, "oats")
    expectEqual(result.free.WHEAT, 125.25, "wheat space")
    expectEqual(result.free.OATS, 7, "oats space")
end)

--- Count the requested crop independently of unit order and duplicate child references.
case("holds separate wanted litres by vehicle", function()
    local a = trailer({ { 120, WHEAT, 1 }, { 10, OATS, 0 }, { 80, WHEAT, 0 } }, "a")
    local b = trailer({ { 300, WHEAT, 0 } }, "b")
    local seen = assert(Cargo.carried(tractor({ b, a, b }), game(), "WHEAT"))
    expectEqual(type(seen.holds), "table", "vehicle holds")
    expectEqual(seen.holds.a, 200, "two units")
    expectEqual(seen.holds.b, 300, "other trailer")
    expectEqual(seen.holds.tractor, 0, "empty vehicle")
end)

--- Enumerate discharge nodes independently of fuel and other fill units.
local function discharge(level, index, unit)
    return {
        getDischargeNodeByIndex = function(_, i) if i == 1 then return { fillUnitIndex = unit or 2 } end end,
        getFillUnitFillLevel = function(_, i) return i == 2 and level or 0 end,
        getFillUnitFillType = function(_, i) return i == 2 and index or OATS end,
    }
end

--- Fallback needs at least one discharge unit and every one must qualify.
case("delivery checks every discharge unit for cargo", function()
    local full = discharge(1, WHEAT)
    expectEqual(Cargo.canDeliver(tractor({ full }), WHEAT), true, "full trailer")
    assert(not Cargo.canDeliver(tractor({}), WHEAT), "no nodes")
    assert(not Cargo.canDeliver(tractor({ full, discharge(0, WHEAT) }), WHEAT), "empty unit accepted")
    assert(not Cargo.canDeliver(tractor({ full, discharge(1, OATS) }), WHEAT), "other crop accepted")
    assert(not Cargo.canDeliver(tractor({ full, discharge(1, WHEAT, -1) }), WHEAT), "bad unit index")
    assert(not Cargo.canDeliver(tractor({ full, { getDischargeNodeByIndex = broken } }), WHEAT), "read failure")
    -- A second node on the same trailer points to the empty first unit.
    function full:getDischargeNodeByIndex(i)
        if i <= 2 then return { fillUnitIndex = 3 - i } end
    end
    assert(not Cargo.canDeliver(tractor({ full }), WHEAT), "second node ignored")
    -- Never infer completeness when the bounded scan finds no terminator.
    function full:getDischargeNodeByIndex(i)
        assert(i <= 100, "node limit exceeded")
        return { fillUnitIndex = 2 }
    end
    assert(not Cargo.canDeliver(tractor({ full }), WHEAT), "unterminated nodes")
end)

case("chain sorts distinct ids and ground follows any counted vehicle", function()
    local a = trailer({}, "z", constant(7))
    local b = trailer({}, "b", constant(3))
    local root = tractor({ a, b, a, trailer({}, "b") })
    local source = { groundDischarge = 7 }
    local seen = assert(Cargo.carried(root, source))
    expectEqual(seen.chain, "b|tractor|z", "sorted unique ids")
    expectEqual(seen.ground, true, "one tips")
    source.groundDischarge = 9
    expectEqual(Cargo.carried(root, source).ground, false, "other states")
    expectEqual(Cargo.carried(root, game()).ground, nil, "no constant")
    local bad = tractor({ trailer({}, "a", broken) })
    expectRefused("raised", Cargo.carried(bad, source))
    expectEqual(Cargo.carried(bad, game()).ground, nil, "unavailable detection")
end)

case("a counted vehicle needs a text id", function()
    expectRefused("getUniqueId", Cargo.carried(tractor({ object({}) }), game()))
    expectRefused("vehicle id", Cargo.carried(tractor({ trailer({}, "") }), game()))
    expectRefused("vehicle id", Cargo.carried(tractor({ trailer({}, 7) }), game()))
end)

case("empty units keep known free capacity and unknown units add nothing", function()
    local root = tractor({ trailer({ { 0, WHEAT, 10 }, { 5, UNKNOWN } }) })
    local result = assert(Cargo.carried(root, game()))
    expectEqual(next(result.byCargo), nil, "no cargo")
    expectEqual(result.free.WHEAT, 10, "empty wheat unit")
end)

case("an empty unknown unit adds free capacity for a wanted cargo it supports", function()
    local units = { { 0, UNKNOWN, 80, takes = WHEAT } }
    local root = tractor({ trailer(units, nil, nil, takes(units)) })
    local result = assert(Cargo.carried(root, game(), "WHEAT"))
    expectEqual(result.free.WHEAT, 80, "empty trailer space")
    expectEqual(next(result.byCargo), nil, "no cargo")
    expectEqual(next(assert(Cargo.carried(root, game())).free), nil, "no wanted cargo")
    expectEqual(next(assert(Cargo.carried(root, game(), "RYE")).free), nil, "unknown wanted cargo")
end)

case("an empty unknown unit that does not support the cargo adds nothing", function()
    for _, supports in ipairs({ constant(false), constant(nil) }) do -- bound: two refusing answers
        local root = tractor({ trailer({ { 0, UNKNOWN, 80, takes = WHEAT } }, nil, nil, supports) })
        expectEqual(next(assert(Cargo.carried(root, game(), "WHEAT")).free), nil, "unsupported")
    end
end)

case("an empty unknown unit without the support method adds nothing", function()
    local root = tractor({ trailer({ { 0, UNKNOWN, 80, takes = WHEAT } }) })
    local result = assert(Cargo.carried(root, game(), "WHEAT"))
    expectEqual(next(result.free), nil, "no capacity")
end)

case("a mixed trailer and fuel tank add only the supported unit", function()
    local units = { { 0, UNKNOWN, 80, takes = WHEAT }, { 0, UNKNOWN, 40, takes = OATS }, { 300, OATS, 50 } }
    local result = assert(Cargo.carried(tractor({ trailer(units, nil, nil, takes(units)) }), game(), "WHEAT"))
    expectEqual(result.free.WHEAT, 80, "trailer only")
    expectEqual(result.free.OATS, 50, "known tank")
    expectEqual(result.byCargo.OATS, 300, "tank level")
    expectEqual(result.byCargo.WHEAT, nil, "empty trailer")
end)

case("invalid levels and capacities refuse the entire reading", function()
    for _, bad in ipairs({ 0 / 0, math.huge, -math.huge, -1, "42", false }) do -- bound: six invalid readings
        local a = trailer({ { 2, WHEAT, 1 } })
        local b = trailer({ { bad, WHEAT, 1 } })
        expectRefused("fill level", Cargo.carried(tractor({ a, b }), game()))
        expectRefused("free capacity", Cargo.carried(tractor({ trailer({ { 1, WHEAT, bad } }) }), game()))
    end
    expectRefused("fill level", Cargo.carried(tractor({ trailer({ { 0 / 0, UNKNOWN } }) }), game()))
    local huge = trailer({ { 1e308, WHEAT, 1 }, { 1e308, WHEAT, 1 } })
    expectRefused("total fill level", Cargo.carried(tractor({ huge }), game()))
end)

case("one broken trailer refuses the whole chain", function()
    local a, b = trailer({ { 42, WHEAT, 1 } }), trailer({ { raises = true } })
    expectRefused("raised", Cargo.carried(tractor({ a, b }), game()))
    expectRefused("getFillUnits", Cargo.carried(tractor({ a, object({ getFillUnits = false }) }), game()))
    expectRefused("invalid vehicle", Cargo.carried(tractor({ a, "trailer" }), game()))
    expectRefused("fill type name", Cargo.carried(tractor({ trailer({ { 2, 99, 0 } }) }), game()))
end)

case("vehicle and unit caps accept the limit and refuse one more", function()
    local full = trailer(copies(100, { 2, WHEAT, 1 }))
    local children = copies(198, object({ getUniqueId = constant("pallet") }))
    children[199] = full
    local result = assert(Cargo.carried(tractor(children), game()))
    expectEqual(result.byCargo.WHEAT, 200, "at both limits")
    expectRefused("too many vehicles", Cargo.carried(tractor(copies(200, full)), game()))
    local over = trailer(copies(101, { 2, WHEAT, 1 }))
    expectRefused("too many fill units", Cargo.carried(tractor({ full, over }), game()))
    local gap = trailer({ [2] = { 2, WHEAT, 1 } })
    expectRefused("gap", Cargo.carried(tractor({ gap }), game()))
end)

case("fill type resolves engine names and refuses unknown or broken lookups", function()
    expectEqual(Cargo.fillType(game(), "WHEAT"), WHEAT, "index")
    expectRefused("unknown", Cargo.fillType(game(), "shown title"))
    expectRefused("name", Cargo.fillType(game(), ""))
    expectRefused("getFillTypeIndexByName", Cargo.fillType({}, "WHEAT"))
    local bad = object({ fillTypeManager = object({ getFillTypeIndexByName = broken }) })
    expectRefused("raised", Cargo.fillType(bad, "WHEAT"))
end)

--- A game whose fill type manager lists `types`, each a { name, title } pair.
local function listing(types)
    local list = {}
    for i, pair in ipairs(types) do -- bound: fixture types
        list[i] = object({ name = pair[1], title = pair[2] })
    end
    return object({ fillTypeManager = object({ getFillTypes = constant(list) }) })
end

local GRAIN = listing({ { "OATS", "Hafer" }, { "WHEAT", "Weizen" } })

case("resolve takes the exact engine name first", function()
    expectEqual(Cargo.resolve(GRAIN, "WHEAT"), "WHEAT", "engine name")
    local both = listing({ { "WHEAT", "a" }, { "Wheat", "b" } })
    expectEqual(Cargo.resolve(both, "Wheat"), "Wheat", "exact before folded")
end)

case("resolve folds ASCII case of the engine name", function()
    expectEqual(Cargo.resolve(GRAIN, "wheat"), "WHEAT", "lower case")
    expectEqual(Cargo.resolve(GRAIN, "Wheat"), "WHEAT", "typed as shown")
end)

case("resolve ignores spaces at both ends", function()
    expectEqual(Cargo.resolve(GRAIN, "  Wheat \t"), "WHEAT", "folded")
    expectEqual(Cargo.resolve(GRAIN, " WHEAT "), "WHEAT", "exact")
end)

case("resolve matches the shown title", function()
    expectEqual(Cargo.resolve(GRAIN, "Weizen"), "WHEAT", "title")
    expectEqual(Cargo.resolve(GRAIN, "weizen"), "WHEAT", "folded title")
end)

case("resolve refuses an unknown or empty name", function()
    expectRefused("unknown", Cargo.resolve(GRAIN, "Barley"))
    expectRefused("name", Cargo.resolve(GRAIN, "   "))
    expectRefused("name", Cargo.resolve(GRAIN, nil))
end)

case("resolve refuses a title two types share", function()
    local shared = listing({ { "WHEAT", "Grain" }, { "BARLEY", "Grain" } })
    expectRefused("title", Cargo.resolve(shared, "grain"))
    expectEqual(Cargo.resolve(shared, "barley"), "BARLEY", "names still resolve")
end)

case("resolve without getFillTypes takes only the exact engine name", function()
    expectEqual(Cargo.resolve(game(), " WHEAT "), "WHEAT", "exact")
    expectRefused("unknown", Cargo.resolve(game(), "Wheat"))
    expectRefused("getFillTypeIndexByName", Cargo.resolve({}, "WHEAT"))
end)

case("integer inputs give floating point outputs", function()
    if math.type then
        local result = Cargo.stations(game({ silo("A", "a", 1, 2) }))
        expectEqual(math.type(result.loading[1].x), "float", "position")
        expectEqual(math.type(Cargo.stock(object({ targetStorages = { store(1) } }), WHEAT)), "float", "stock")
        local load = Cargo.carried(tractor({ trailer({ { 2, WHEAT, 1 } }) }), game())
        expectEqual(math.type(load.byCargo.WHEAT), "float", "load")
        expectEqual(math.type(load.free.WHEAT), "float", "free")
        expectEqual(math.type(Cargo.fillType(game(), "WHEAT")), "float", "fill type")
    end
end)

case("source global and dofile result agree", function()
    expectEqual(BullShiftGameCargo, Cargo, "global")
end)

Spec.run()

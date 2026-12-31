-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Read stations, stock, vehicle cargo and clearance for the bullshift mod (issues 155, 158 and 159).
--
-- GIANTS script documentation v1.20 describes the station tables, supported and accepted fill types,
-- AI targets, storage levels, child vehicles, fill units and fill type lookups. A game probe still has
-- to confirm the unique placeable id and unit quantisation. Keep litres and coordinates as floats.
--
-- The caller supplies storageSystem, fillTypeManager, unknownFillType and optionally groundDischarge
-- (Dischargeable.DISCHARGE_STATE_GROUND for getDischargeState) in game. No game globals are
-- read. Only find returns a game object. A failed read gives nil and a reason, except that stations
-- reports failures alongside the stations it could read. Limit each station, storage or fill type
-- table to 5000 entries. Larger tables fail the read that needs them.
-- Cargo and clearance share the 200-vehicle limit. Combined clearance has not been tried in the game yet.
-- carried reports the wanted litres by vehicle id. canDeliver checks only units named by discharge nodes
-- (GIANTS script documentation v1.20, Dischargeable). Neither change has been tried in the game yet.
-- Loaded with source() this defines BullShiftGameCargo. With dofile it also returns the table.

local GameCargo = {}
local MAX_ENTRIES, MAX_VEHICLES, MAX_UNITS = 5000, 200, 100
local STATIONS = { loading = "getLoadingStations", unloading = "getUnloadingStations" }

--- Protect field access and calls together. Never pass a game error object to the caller or its __tostring.
local function guarded(read, ...)
    local ok, value = pcall(read, ...)
    if ok then
        return value
    end
    return nil, type(value) == "string" and value or "game read failed"
end

--- Call a required method inside the enclosing guarded read, preserving self and multiple results.
local function call(object, name, ...)
    local method = object and object[name]
    assert(type(method) == "function", name .. " is missing")
    return method(object, ...)
end

local function isText(value)
    return type(value) == "string" and value ~= ""
end

local function trimmed(text)
    return (text:match("^%s*(.-)%s*$"))
end

--- Trim spaces at both ends and fold only ASCII letters, independent of the runtime's locale.
-- The one folding of the mod: JobDrive matches station names with it, resolve matches cargo names and titles.
function GameCargo.folded(text)
    return (trimmed(text):gsub("[A-Z]", function(letter) return string.char(letter:byte() + 32) end))
end

local function finite(value, what)
    assert(type(value) == "number" and value > -math.huge and value < math.huge, what .. " must be finite")
    return value * 1.0
end

local function litres(value, what)
    value = finite(value, what)
    assert(value >= 0, what .. " must be non-negative")
    return value
end

local function fillIndex(index)
    assert(type(index) == "number" and index > 0 and index < math.huge and index % 1 == 0, "invalid fill type index")
    return index
end

local function cargoName(game, index)
    local fill = call(game.fillTypeManager, "getFillTypeByIndex", fillIndex(index))
    local name = type(fill) == "table" and fill.name
    assert(isText(name), "missing fill type name")
    return name
end

--- Bound even a custom pairs iterator. The first entry past the limit fails the enclosing read.
local function entries(items, limit, what)
    assert(type(items) == "table", what .. " must be a table")
    local step, state, first = pairs(items)
    local count = 0
    return function(_, key)
        local nextKey, value = step(state, key)
        if nextKey ~= nil then
            count = count + 1
            assert(count <= limit, "too many " .. what)
        end
        return nextKey, value
    end, nil, first
end

--- Collect one kind before reading any station so an oversized table never gives a partial list or match.
local function stationList(game, kind)
    local method = STATIONS[kind]
    assert(method, "invalid station kind")
    local list = {}
    local stations = call(game.storageSystem, method)
    for _, station in entries(stations, MAX_ENTRIES, kind .. " stations") do -- bound: MAX_ENTRIES
        list[#list + 1] = station
    end
    return list
end

local function stationId(station)
    local owner = station.owningPlaceable
    local getId = owner and owner.getUniqueId
    if type(getId) == "function" then
        local id = getId(owner)
        if isText(id) then
            return id
        end
    end
end

--- Combine the two sets by index. Try targets in index order so pairs order cannot change the coordinates.
local function stationCargo(game, station, sells)
    local cargo, indices, seen = {}, {}, {}
    local function include(types)
        if types == nil then
            return
        end
        for index in entries(types, MAX_ENTRIES, "station fill types") do -- bound: MAX_ENTRIES per set
            if index ~= game.unknownFillType and not seen[index] then
                cargo[cargoName(game, index)] = true
                indices[#indices + 1] = index
                seen[index] = true
            end
        end
    end
    include(station.supportedFillTypes)
    if sells then
        include(station.acceptedFillTypes)
    end
    table.sort(indices)
    if #indices == 0 then
        indices[1] = game.unknownFillType
    end
    for i = 1, #indices do -- bound: two fill type sets of at most MAX_ENTRIES each
        local x, z = call(station, "getAITargetPositionAndDirection", indices[i])
        if x ~= nil then
            return cargo, finite(x, "target x"), finite(z, "target z")
        end
    end
    return cargo
end

local function snapshot(game, station)
    local name = call(station, "getName")
    assert(isText(name), "invalid station name")
    local sells = station.isSellingPoint
    assert(sells == nil or type(sells) == "boolean", "invalid selling point flag")
    local cargo, x, z = stationCargo(game, station, sells)
    return { id = stationId(station), name = name, x = x, z = z, sells = sells == true, cargo = cargo }
end

--- First engine name in one set but absent from the other, independent of pairs order.
local function firstOnly(cargo, other)
    local first
    for name in pairs(cargo) do -- bound: at most MAX_ENTRIES supported plus MAX_ENTRIES accepted
        if not other[name] and (first == nil or name < first) then
            first = name
        end
    end
    return first
end

--- Missing ids and targets sort first. Break exact ties by sale flag and then the first differing cargo name.
local function before(a, b)
    if a.name ~= b.name then
        return a.name < b.name
    end
    if a.id ~= b.id then
        return (a.id or "") < (b.id or "")
    end
    if a.x ~= b.x then
        return (a.x or -math.huge) < (b.x or -math.huge)
    end
    if a.z ~= b.z then
        return (a.z or -math.huge) < (b.z or -math.huge)
    end
    if a.sells ~= b.sells then
        return not a.sells
    end
    local left, right = firstOnly(a.cargo, b.cargo), firstOnly(b.cargo, a.cargo)
    return left ~= nil and (right == nil or left < right)
end

--- Return sorted loading and unloading snapshots and a list of skipped stations or unreadable kinds.
function GameCargo.stations(game)
    local result, skipped = { loading = {}, unloading = {} }, {}
    for _, kind in ipairs({ "loading", "unloading" }) do -- bound: two kinds
        local list, reason = guarded(stationList, game, kind)
        if list == nil then
            skipped[#skipped + 1] = { what = kind, reason = reason }
        else
            local items = result[kind]
            for i = 1, #list do -- bound: MAX_ENTRIES
                local item, why = guarded(snapshot, game, list[i])
                if item then
                    items[#items + 1] = item
                else
                    skipped[#skipped + 1] = { what = kind .. " station " .. i, reason = why }
                end
            end
            table.sort(items, before)
        end
    end
    return result, skipped
end

--- Return the raw game station for a kind and non-empty placeable id, or nil and a reason.
-- Ignore stations whose owner cannot be read. Use the returned object only for further reads.
function GameCargo.find(game, kind, id)
    if not isText(id) then
        return nil, "missing station id"
    end
    local list, reason = guarded(stationList, game, kind)
    if not list then
        return nil, reason
    end
    for i = 1, #list do -- bound: MAX_ENTRIES
        if guarded(stationId, list[i]) == id then
            return list[i]
        end
    end
    return nil, "station not found"
end

local function readStock(station, index)
    fillIndex(index)
    assert(not station.isSellingPoint, "selling point has no stock")
    local seen, total = {}, 0.0
    for _, field in ipairs({ "sourceStorages", "targetStorages" }) do -- bound: two storage tables
        local stores = station[field]
        if stores ~= nil then
            for key, value in entries(stores, MAX_ENTRIES, "storages") do -- bound: MAX_ENTRIES per table
                local store = value
                if type(key) == "table" and type(key.getFillLevel) == "function" then
                    store = key
                end
                if not seen[store] then
                    seen[store] = true
                    total = total + litres(call(store, "getFillLevel", index), "storage level")
                end
            end
        end
    end
    assert(next(seen), "station has no storages")
    return finite(total, "stock")
end

--- Sum litres once per storage across both tables. Refuse selling points, absent stores and failed reads.
function GameCargo.stock(station, fillTypeIndex)
    return guarded(readStock, station, fillTypeIndex)
end

--- Validate every list key before summing. The length operator alone can hide a hole or an extra unit.
local function listSize(list, limit, what)
    local size, last = 0, 0
    for i in entries(list, limit, what) do -- bound: MAX_VEHICLES or MAX_UNITS
        assert(type(i) == "number" and i >= 1 and i % 1 == 0, "invalid index in " .. what)
        size, last = size + 1, math.max(last, i)
    end
    assert(last == size, "gap in " .. what)
    return size
end

--- Visit each listed vehicle once. Report whether the list included the towing vehicle.
local function visitVehicles(vehicle, visit)
    local children, seen = call(vehicle, "getChildVehicles"), {}
    local count = listSize(children, MAX_VEHICLES, "vehicles")
    for i = 1, count do -- bound: MAX_VEHICLES
        local child = children[i]
        if not seen[child] then
            seen[child] = true
            visit(child)
        end
    end
    return seen[vehicle], count
end

local function readSize(vehicle, metresPerUnit)
    local widest, tallest = 0, 0
    local function include(width, height)
        width, height = finite(width, "vehicle width"), finite(height, "vehicle height")
        assert(width > 0 and height > 0, "invalid vehicle dimensions")
        widest, tallest = math.max(widest, width), math.max(tallest, height)
    end
    local function memberSize(member)
        local size = member.size
        if type(size) == "table" then include(size.width, size.height) end
    end
    local listed, count = visitVehicles(vehicle, memberSize)
    if not listed then
        assert(count < MAX_VEHICLES, "too many vehicles")
        memberSize(vehicle)
    end
    if vehicle.getAIAgentSize ~= nil then
        local width, _, _, _, height = call(vehicle, "getAIAgentSize")
        if width ~= nil or height ~= nil then include(width, height) end
    end
    if widest == 0 then return nil end
    local scale = finite(metresPerUnit, "metres per unit")
    local width = finite(widest * scale, "width in metres")
    local height = finite(tallest * scale, "height in metres")
    assert(scale > 0 and width > 0 and height > 0, "invalid vehicle dimensions")
    return { width = width, height = height }
end

--- Take the largest single width and height independently, including any AI agent size, at the position scale.
-- An off-centre or folded-out tool can reach beyond its stated width. Skip members without a size table.
-- No dimensions give nil without a reason. Invalid dimensions or a failed read give nil and a reason.
function GameCargo.vehicleSize(vehicle, metresPerUnit)
    return guarded(readSize, vehicle, metresPerUnit)
end

--- Stop at the first missing node. Without a terminator the bounded scan is incomplete.
local function readDelivery(vehicle, index)
    fillIndex(index)
    local found = false
    -- Ignore fuel and other fill units not named by a discharge node.
    local function inspect(member)
        assert(type(member) == "table" or type(member) == "userdata", "invalid discharge vehicle")
        if member.getDischargeNodeByIndex == nil then return end
        for i = 1, MAX_UNITS do -- bound: MAX_UNITS discharge node reads per vehicle
            local node = call(member, "getDischargeNodeByIndex", i)
            if node == nil then return end
            local unit = fillIndex(node.fillUnitIndex)
            assert(unit <= MAX_UNITS, "invalid discharge unit")
            local amount = litres(call(member, "getFillUnitFillLevel", unit), "discharge level")
            assert(amount > 0, "empty discharge unit")
            assert(call(member, "getFillUnitFillType", unit) == index, "different discharge cargo")
            found = true
        end
        error("incomplete discharge list")
    end
    local listed, count = visitVehicles(vehicle, inspect)
    if not listed then
        assert(count < MAX_VEHICLES, "too many vehicles")
        inspect(vehicle)
    end
    return found
end

--- Require at least one unloadable unit and a positive level of the requested type in every one.
function GameCargo.canDeliver(vehicle, index)
    return guarded(readDelivery, vehicle, index)
end

local function addFree(result, vehicle, i, index, name)
    local free = litres(call(vehicle, "getFillUnitFreeCapacity", i, index), "free capacity")
    result.free[name] = finite((result.free[name] or 0) + free, "total free capacity")
end

--- An empty unit reports the unknown type. It adds free capacity only for the wanted cargo it supports.
local function addUnits(result, vehicle, game, wanted, cargo)
    assert(type(vehicle) == "table" or type(vehicle) == "userdata", "invalid vehicle")
    if vehicle.getFillUnits == nil then return 0 end
    local held = 0
    local units = call(vehicle, "getFillUnits")
    local supports = wanted and type(vehicle.getFillUnitSupportsFillType) == "function"
    for i = 1, listSize(units, MAX_UNITS, "fill units") do -- bound: MAX_UNITS
        local level = litres(call(vehicle, "getFillUnitFillLevel", i), "fill level")
        local index = call(vehicle, "getFillUnitFillType", i)
        if index ~= game.unknownFillType then
            local name = cargoName(game, index)
            addFree(result, vehicle, i, index, name)
            if level > 0 then
                if name == cargo then held = held + level end
                result.byCargo[name] = finite((result.byCargo[name] or 0) + level, "total fill level")
            end
        elseif supports and call(vehicle, "getFillUnitSupportsFillType", i, wanted.index) then
            addFree(result, vehicle, i, wanted.index, wanted.name)
        end
    end
    return held
end

--- Keep each id's wanted litres alongside the aggregate levels and capacities.
local function readCarried(vehicle, game, cargo)
    local carrier = call(vehicle, "getUniqueId")
    assert(isText(carrier), "missing carrier id")
    local result = { carrier = carrier, byCargo = {}, free = {}, holds = {} }
    local index = cargo ~= nil and GameCargo.fillType(game, cargo)
    local wanted = index and { name = cargo, index = index }
    local ids, included = {}, {}
    if game.groundDischarge ~= nil then
        result.ground = false
    end
    -- Visit each distinct vehicle only once, including vehicles without cargo.
    visitVehicles(vehicle, function(child)
        local held = addUnits(result, child, game, wanted, cargo)
        local id = child == vehicle and carrier or call(child, "getUniqueId")
        assert(isText(id), "missing vehicle id")
        result.holds[id] = (result.holds[id] or 0) + held
        if not included[id] then
            ids[#ids + 1], included[id] = id, true
        end
        if result.ground == false and child.getDischargeState ~= nil then
            result.ground = call(child, "getDischargeState") == game.groundDischarge
        end
    end)
    table.sort(ids)
    result.chain = table.concat(ids, "|")
    return result
end

--- Count each vehicle once. Empty units of known type still add free capacity. A unit of unknown type (the game's
-- empty unit) adds free capacity for the optional wanted engine cargo name only when
-- getFillUnitSupportsFillType(i, index) is truthy; without that method, without a resolvable wanted cargo or for
-- a unit that does not support it, the unit adds nothing.
-- holds maps each vehicle id to its litres of the wanted cargo.
-- Chain joins distinct vehicle ids in sorted order. Ground reports any ground discharge or nil without the constant.
-- Every counted vehicle needs a non-empty text id, including vehicles without fill units.
-- Refuse the whole reading on an error, above 200 vehicle entries or above 100 units on any vehicle.
function GameCargo.carried(vehicle, game, cargo)
    return guarded(readCarried, vehicle, game, cargo)
end

local function readIndex(game, name)
    assert(isText(name), "missing fill type name")
    local index = call(game.fillTypeManager, "getFillTypeIndexByName", name)
    assert(index ~= game.unknownFillType, "unknown fill type")
    return fillIndex(index) * 1.0
end

--- Resolve an engine name to its numeric index, or return nil and a reason for an unknown or invalid type.
function GameCargo.fillType(game, name)
    return guarded(readIndex, game, name)
end

--- Keep the first engine name a match kind finds; another name for the same kind makes it ambiguous (false).
local function remember(found, kind, name)
    if found[kind] == nil then
        found[kind] = name
    elseif found[kind] ~= name then
        found[kind] = false
    end
end

local function readCargo(game, typed)
    assert(type(typed) == "string" and trimmed(typed) ~= "", "missing fill type name")
    local exact, manager = trimmed(typed), game.fillTypeManager
    if type(manager and manager.getFillTypes) ~= "function" then
        readIndex(game, exact)
        return exact
    end
    local wanted, found = GameCargo.folded(exact), {}
    for _, fill in entries(call(manager, "getFillTypes"), MAX_ENTRIES, "fill types") do -- bound: MAX_ENTRIES
        local name = type(fill) == "table" and fill.name
        if isText(name) then
            if name == exact then
                return name
            end
            if GameCargo.folded(name) == wanted then
                remember(found, "name", name)
            end
            if isText(fill.title) and GameCargo.folded(fill.title) == wanted then
                remember(found, "title", name)
            end
        end
    end
    assert(found.name ~= false, "fill type name is not unique")
    assert(found.name or found.title ~= false, "fill type title is not unique")
    return assert(found.name or found.title, "unknown fill type")
end

--- Resolve typed cargo text to an engine fill type name, or return nil and a reason. Spaces at both ends are
-- ignored. Order: the exact engine name, then the engine name and then the shown title (fill.title), both with
-- ASCII case folded; a folded name or title that two types share matches nothing. Without
-- fillTypeManager:getFillTypes only the exact engine name resolves, through getFillTypeIndexByName.
function GameCargo.resolve(game, typed)
    return guarded(readCargo, game, typed)
end

BullShiftGameCargo = GameCargo
return GameCargo

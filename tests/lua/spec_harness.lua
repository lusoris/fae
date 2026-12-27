-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Shared harness for the Lua specs under tests/lua, run outside the game.
-- A spec loads it with `dofile`, registers cases with `case`, checks with
-- `expectEqual`, `expectRefused`, `expectIntegerLimits` and `expectTableRefusals`,
-- and ends with `run`, which runs every case
-- under pcall, prints one "FAIL <case>: <message>" line per failed case and a
-- final "ok <n>" or "failed <k> of <n>", and exits 1 on any failure.

local Harness = {}
local cases = {}

--- Register one named case; `body` fails by raising.
function Harness.case(name, body)
    cases[#cases + 1] = { name = name, body = body }
end

--- Fail the calling case unless `actual` equals `expected`.
function Harness.expectEqual(actual, expected, what)
    if actual ~= expected then
        error(what .. ": expected " .. tostring(expected) .. ", got " .. tostring(actual), 2)
    end
end

--- Expect a refusal: a nil result plus a reason containing the given text.
function Harness.expectRefused(fragment, result, reason)
    if result ~= nil then
        error("expected a refusal, got " .. tostring(result), 2)
    end
    if type(reason) ~= "string" or not string.find(reason, fragment, 1, true) then
        error("refusal reason " .. tostring(reason) .. " lacks " .. fragment, 2)
    end
end

local unpackArgs = unpack or table.unpack

--- Compare a scalar or record field, including frame axes that compare by name and sign.
local function expectField(actual, expected, what)
    if type(actual) == "number" then
        assert(actual > -math.huge and actual < math.huge, what .. " is not finite")
    end
    Harness.expectEqual(actual, expected, what)
end

--- Compare one result, including every field of a returned position, frame or stamp.
local function expectResult(actual, expected, kind, what)
    Harness.expectEqual(type(actual), kind, what)
    Harness.expectEqual(type(expected), kind, what .. " float input")
    if kind ~= "table" then
        expectField(actual, expected, what)
        return
    end
    local hasNumber = false
    for key, value in pairs(expected) do -- bound: fields of the float result
        hasNumber = hasNumber or type(value) == "number"
        expectField(actual[key], value, what .. "." .. tostring(key))
    end
    assert(hasNumber, what .. " has no numeric fields")
    for key in pairs(actual) do -- bound: fields of the integer result
        assert(expected[key] ~= nil, what .. " has an extra field " .. tostring(key))
    end
end

--- Vary just one argument or field, then restore it for the next pair of calls.
local function checkInteger(fn, row, slot, value, name)
    -- An optional adapter supplies fresh state for each call or wraps a field fixture in an array.
    if row.invoke then
        local exported = fn
        fn = function(...) return row.invoke(exported, ...) end
    end
    local args = row.args
    local target, key = args, slot
    if type(slot) == "table" then
        target, key = args[slot[1]], slot[2]
        name = name .. " argument " .. slot[1]
    end
    local what = name .. "[" .. key .. "] at " .. tostring(value)
    local saved = target[key]
    assert(type(saved) == "number", what .. " needs a numeric fixture")
    target[key] = value
    local result, second = fn(unpackArgs(args))
    target[key] = value + 0.0
    local expected, other = fn(unpackArgs(args))
    target[key] = saved
    if result == nil or expected == nil then
        Harness.expectRefused("", result, second)
        Harness.expectRefused("", expected, other)
        return
    end
    expectResult(result, expected, row.result or "number", what)
    expectResult(second, other, row.second or "nil", what .. " second result")
end

--- Require a row for each exported function. With integer subtypes, compare both integer limits to their
-- float equivalents at each numeric slot (argument index or { index, field }). Check finite numeric results,
-- matching records and booleans, or refusals with string reasons. Other runtimes check row coverage only.
-- Rows supply args and numbers, plus result and second types when they differ from number and nil.
-- Optional row.invoke(exported, ...) prepares the arguments and returns the results to compare on each call.
function Harness.expectIntegerLimits(module, rows)
    for name, fn in pairs(module) do -- bound: module exports
        if type(fn) == "function" then
            local row = assert(rows[name], "missing integer limits row for " .. name)
            if math.type then
                for _, slot in ipairs(row.numbers) do -- bound: numeric slots in this row
                    checkInteger(fn, row, slot, math.maxinteger, name)
                    checkInteger(fn, row, slot, math.mininteger, name)
                end
            end
        end
    end
end

--- Require exactly nil and a non-empty reason, without an exception or extra results.
local function expectTableRefusal(label, ok, result, reason, ...)
    assert(ok, label .. " raised")
    assert(result == nil and type(reason) == "string" and reason ~= "" and select("#", ...) == 0,
        label .. " must return nil and a reason")
end

--- A public function without a row fails the case. Replace each argument listed in row.tables with
-- a table whose missing-field reads raise, then one that also hides its metatable with __metatable = false.
-- Optional replacements map valid fixtures to additional protected tables. Each call must return only
-- nil and a non-empty string reason, without raising. Restore the original argument after each set.
function Harness.expectTableRefusals(module, rows, replacements)
    local function raise() error("field read") end
    local raising = setmetatable({}, { __index = raise })
    local hidden = setmetatable({}, { __index = raise, __metatable = false })
    local count = 0
    for name, call in pairs(module) do -- bound: at most 64 module entries
        count = count + 1
        assert(count <= 64, "too many module exports")
        if type(call) == "function" then
            local row = assert(rows[name], "missing table argument row for " .. name)
            for _, position in ipairs(row.tables) do -- bound: table arguments listed in this row
                local label = name .. " argument " .. position
                local valid = row[position]
                row[position] = raising
                expectTableRefusal(label, pcall(call, unpackArgs(row)))
                row[position] = hidden
                expectTableRefusal(label .. " (__metatable = false)", pcall(call, unpackArgs(row)))
                if replacements and replacements[valid] then
                    row[position] = replacements[valid]
                    expectTableRefusal(label .. " (protected fixture)", pcall(call, unpackArgs(row)))
                end
                row[position] = valid
            end
        end
    end
end

--- Run every registered case, print the summary line and exit 1 when any case failed.
function Harness.run()
    local failed = 0
    for _, entry in ipairs(cases) do -- bound: number of cases
        local ok, message = pcall(entry.body)
        if not ok then
            failed = failed + 1
            print("FAIL " .. entry.name .. ": " .. tostring(message))
        end
    end
    if failed > 0 then
        print("failed " .. failed .. " of " .. #cases)
        os.exit(1)
    end
    print("ok " .. #cases)
end

return Harness

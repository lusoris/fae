-- SPDX-FileCopyrightText: 2026 Lusoris
-- SPDX-License-Identifier: EUPL-1.2

--- Shared harness for the Lua specs under tests/lua, run outside the game.
-- A spec loads it with `dofile`, registers cases with `case`, checks with
-- `expectEqual` and `expectRefused`, and ends with `run`, which runs every case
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

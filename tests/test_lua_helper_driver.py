# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the native helper against strict fakes and require each mutant to fail its named case."""

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
DRIVER = SOURCE / "HelperDriver.lua"

# Defect, unique source text, replacement, case that must fail.
DEFECTS = (
    ("partial share permits delivery", "plan.covered == true and ", "",
     "uncounted wheat keeps the loading refusal and prevents delivery"),
    ("fresh reading ignored", "engine.canDeliver(vehicle, cargo) ~= true", "false",
     "delivery refuses a second crop"),
    ("delivery tried first with cargo", 'create(engine.types, "LOAD_AND_DELIVER", vehicle)',
     'create(engine.types, plan.aboard and "DELIVER" or "LOAD_AND_DELIVER", vehicle)',
     "only a refused load with cargo aboard starts a single delivery"),
    ("aboard check removed", 'type(aboard) == "number" and aboard > 0 and aboard < math.huge', "true",
     "zero or unknown cargo cannot trigger delivery"),
    ("changed delivery plan", " and (not trip.aboard or trip.aboard == plan.aboard)", "",
     "only a refused load with cargo aboard starts a single delivery"),
    ("validation refusal replaced", "return nil, reason, type(message)", 'return nil, "delivery failed", type(message)',
     "failed delivery checks preserve the loading refusal"),
    ("diagnostic shown as validation", "return nil, problem, message", "return nil, problem, problem",
     "only validation text is a player message"),
    ("bad list accepted", '    assert(type(jobs) == "table", "invalid active job list")\n', "",
     "a malformed active list cannot acknowledge a stop"),
    ("wrong type", '"LOAD_AND_DELIVER"', '"DELIVER"',
     "native prepares validates and starts in order with the requested values"),
    ("loop lost", "plan.trips > 1", "false",
     "only repeat trips loop"),
    ("validation ignored", "if valid ~= true then", "if false then",
     "preflight refusals cannot start even after an earlier valid check"),
    ("unchecked client", "engine.isServer == true", "true",
     "client cannot check or start even if server status changed"),
    ("farm not rechecked", "trip.farm == engine.farmId()", "true",
     "start refuses changed plan vehicle eligibility farm or missing token"),
    ("error object leaked", 'type(value) == "string" and value or "helper call failed"', "value",
     "each preparation call can raise an opaque error without escaping"),
    ("published job lost", "running = trip\n", "running = nil\n",
     "failed start remains stoppable if already published"),
    ("activation grace too long", "elapsed < 2", "elapsed <= 2",
     "the initial window expires at two seconds and closes on activation"),
    ("vehicle alone", "active(engine, running) and running.vehicle", "running.vehicle",
     "both exact active job and active vehicle are required"),
    ("stale epoch accepted", " and trip.epoch == token.epoch", "",
     "copied token checks all fields and foreign calls change nothing"),
    ("stop failure forgotten", "guarded(false, stop, token)", "guarded(true, stop, token)",
     "failed poll and stop reads keep the job available for cleanup"),
    ("stopped job retained", "        running = nil\n", "",
     "copied token checks all fields and foreign calls change nothing"),
)


class HelperDriverSpecTest(lua_spec.LuaSpecCase):
    """Run on installed 5.1 runtimes and exercise the mutations on the first runtime."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "helper_driver_spec.lua"
    MODULES = (SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "Handover.lua", DRIVER,
               SOURCE / "GameCargo.lua")
    MUTATED = DRIVER
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects


if __name__ == "__main__":
    unittest.main()

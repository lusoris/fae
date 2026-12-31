# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay helper trips and require a named failing Lua case for each planted defect."""

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
AUTO = SOURCE / "AutoShell.lua"

# Defect, unique source text, replacement, case that must fail.
DEFECTS = (
    ("driver-specific text", 'return AUTO .. "driving"', 'return AUTO .. "driving_" .. auto.claimant:sub(8)',
     "check refusal offers the same plan to the next driver and names it"),
    ("partial share reported as covered", "covered = covered", "covered = true",
     "the plan distinguishes a counted load from a partial share"),
    ("old capacity accepted", "aboard == nil or ", "",
     "failed handoff reading refuses the old capacity"),
    ("stale custody instead of fresh cargo", "aboard = aboard", "aboard = job.loaded",
     "the handover uses freshly measured job cargo only"),
    ("missing cargo in driver plan", "aboard = aboard, ", "",
     "native delivery after a player load adds only an unload and settles before release"),
    ("stale capacity", "local current, waiting = DriveShell.plan(shell)", "local current, waiting = trip, pending",
     "handoff counts trips with the capacity read during flush"),
    ("last refusal silent", "if auto.refused and auto.log then",
     "if i < #auto.names and auto.refused and auto.log then",
     "all refuse once per toggle and only the last reason shows"),
    ("one extra character", "if #chars == 80 then", "if #chars == 81 then",
     "native refusal keeps the key and bounds the engine message to one line"),
    ("retry finished job", "and held(job, trip)", "",
     "a finished job retaining its claimant and epoch gets no second check"),
    ("board refusal treated as check", "auto.refused and returned == nil", "returned == nil",
     "board refusal after a successful check never falls back"),
    ("retry failed start", "if not retry then", "if false then",
     "failed start never offers the job to another driver"),
    ("no wait", "auto.now + 3", "auto.now",
     "ended before the last sample still delivers"),
    ("wait restarted", "auto.deadline or auto.now", "auto.now",
     "ended flushes at three seconds and VS06 keeps the loaded job open"),
    ("no takeover flush", "        flush(auto, shell)\n        return exited", "        return exited",
     "takeover flushes before the epoch rises"),
    ("wrong claimant", "auto.claimant or claimant", "claimant",
     "helper delivers while the player walks away"),
    ("restore dropped", "Handover.restore(board)", "0",
     "restore reopens a saved helper claim without driver calls"),
    ("cargo aboard excluded", "/ trip.capacity", "/ (trip.capacity - job.loaded)",
     "trip count includes cargo aboard once at the capacity boundary"),
    ("zero trips", "math.max(1, math.ceil", "math.max(0, math.ceil",
     "a claim with all litres recorded still requests at least one trip"),
    ("delivered ignored", "job.quantity - job.delivered", "job.quantity",
     "player unload changes remaining trips or finishes before begin"),
    ("unflushed exit", "flush(auto, auto.shell)", "",
     "blocked gone and failed polls close transfers immediately"),
    ("stop assumed", "if stopped == true then", "if true then",
     "stop failures keep the vehicle and retry only on ticks"),
    ("lost vehicle", "return auto.vehicle", "return nil",
     "helper delivers while the player walks away"),
    ("old deadline", "auto.vehicle, auto.deadline = plan.vehicle, nil", "auto.vehicle = plan.vehicle",
     "each helper trip gets a fresh wait and reason"),
    ("error swallowed", "if not ok then error(problem, 0) end", "",
     "guidance failure reaches the caller after polling"),
    ("finished shows stale", 'if job and job.state == "finished" then', "if false then",
     "a flush that delivers leaves no stale exit reason"),
    ("player completion notice", 'notice(auto, AUTO .. "job", job)', 'notice(auto, AUTO .. "job")',
     "player unload changes remaining trips or finishes before begin"),
    ("shell required for poll", "local state, reason = Handover.tick", "if not shell then return end\n"
     "    local state, reason = Handover.tick", "a helper can exit without a guidance shell"),
    ("short notice", "auto.now + 10", "auto.now + 9",
     "ended flushes at three seconds and VS06 keeps the loaded job open"),
    ("empty vehicle accepted", " or trip.capacity <= 0", "",
     "idle refusals respect job vehicle and check order without writes"),
    ("poll missing", ' or type(poll) ~= "function"', "",
     "bad boards and incomplete drivers refuse construction"),
)


class AutoShellSpecTest(lua_spec.LuaSpecCase):
    """Run on installed 5.1 runtimes and check mutations on the first runtime."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "auto_shell_spec.lua"
    MODULES = (
        SOURCE / "Units.lua", SOURCE / "RoadGraph.lua", SOURCE / "RoadImport.lua", SOURCE / "Guidance.lua",
        SOURCE / "GameCargo.lua", SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "JobDrive.lua",
        SOURCE / "Receipts.lua", SOURCE / "Haul.lua", SOURCE / "DriveShell.lua", SOURCE / "Handover.lua", AUTO,
        SOURCE / "HelperDriver.lua",
    )
    MUTATED = AUTO
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects


if __name__ == "__main__":
    unittest.main()

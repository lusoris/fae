# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the job drive spec on installed Lua runtimes and require named failures for planted defects."""

from __future__ import annotations

import unittest

import lua_spec

LUA = lua_spec.ROOT / "lua" / "fae"
DRIVE = LUA / "JobDrive.lua"

# Each row names the defect, its anchor, its replacement and the case that must fail.
DEFECTS = (
    (
        "leave at the arrival radius",
        "40.0, 60.0, 250.0",
        "40.0, 40.0, 250.0",
        "a partial load stays at 50 m for 100 frames and leaves beyond 60 m",
    ),
    (
        "swap compass axes",
        "atan2(east, north)",
        "atan2(north, east)",
        "no roads give direct bearings clockwise from north",
    ),
    (
        "take the first of two matching names",
        "multiple, match = match ~= nil, item",
        "multiple, match = false, match or item",
        "place prefers exact ids and filters duplicate names by cargo",
    ),
    (
        "retry each frame",
        "seconds >= drive.retry",
        "seconds >= 0",
        "a refused retarget waits five seconds before resuming",
    ),
    (
        "omit final distance",
        "road.remaining + drive.off",
        "road.remaining",
        "full trip counts road and final metres then loads unloads and finishes",
    ),
    (
        "ignore initial cargo",
        "not drive.target or drive.target == drive.destination",
        "drive.target == drive.destination",
        "cargo at start and arrival before the edge end override the road goal",
    ),
    (
        "keep guiding past the station",
        'phase == "loading" or phase == "unloading"',
        'phase == "loading"',
        "cargo at start and arrival before the edge end override the road goal",
    ),
    (
        "forget a full trailer",
        "seen.capacity <= TOLERANCE",
        "false",
        "capacity and half litre tolerance allow a second trip",
    ),
    (
        "discard the next turn",
        "turn = road.next",
        "turn = nil",
        "guidance forwards turns and points and recovers after leaving the road",
    ),
    (
        "choose the more expensive endpoint",
        "not first or b < a",
        "not first or b > a",
        "goal compares reachable endpoints and enforces the road radius",
    ),
    (
        "compare road lengths alone",
        "length + off, plan",
        "length, plan",
        "goal compares reachable endpoints and enforces the road radius",
    ),
    (
        "skip sparse list check",
        "return count == last",
        "return true",
        "place refuses unknown names unsuitable cargo and missing coordinates",
    ),
    (
        "skip index validation for completed jobs",
        "if visited.edges == nil then",
        "if visited.edges == nil and seen.delivered < job.quantity then",
        "already delivered jobs still check the world and accept corrected observations",
    ),
    (
        "accumulate retry rounding errors",
        "drive.retry - CLOCK_EPSILON",
        "drive.retry",
        "a roadless start retries only after five seconds",
    ),
    (
        "forget the stop",
        "drive.stopped = true",
        "drive.stopped = false",
        "caller snapshots are independent and stop is permanent",
    ),
    (
        "round metres down",
        "metres / 10.0 + 0.5",
        "metres / 10.0",
        "lines round metres and kilometres and show the next turn",
    ),
    (
        "accept non-finite elapsed time",
        "or not amount(seconds)",
        "or type(seconds) ~= \"number\" or seconds < 0",
        "refused samples leave the leg and retry timer unchanged",
    ),
    (
        "discard the retry countdown",
        "drive.retry = drive.retry - seconds",
        "drive.retry = RETRY",
        "a roadless start retries only after five seconds",
    ),
    (
        "keep the caller's vehicle",
        "vehicle = { width = vehicle.width + 0.0, height = vehicle.height + 0.0 }",
        "vehicle = vehicle",
        "caller snapshots are independent and stop is permanent",
    ),
    (
        "next leg keeps the old network",
        "if drive.guidance and drive.guidance.graph == drive.world.graph then",
        "if drive.guidance then",
        "unaffected routes stay steady through rebase and switch networks on the next leg or replan",
    ),
    (
        "phase reset by rebase",
        'if drive.phase == "done" or drive.phase == "loading" or drive.phase == "unloading" then',
        "drive.phase = nil\n    if false then",
        "rebase during loading and unloading keeps phase and cargo and plans the next leg on the new network",
    ),
    (
        "rebase ignores broken remaining route",
        "if remainingRouteHolds(drive) then",
        "if drive.guidance ~= nil then",
        "broken remaining route replans at once on the new network and falls back when roadless",
    ),
    (
        "rebase checks passed edges instead of remaining tail",
        "if #route.edges == 0 or idx <= 1 then",
        "if true then",
        "broken remaining route replans at once on the new network and falls back when roadless",
    ),
    (
        "off-route replan ignores new network",
        "if drive.guidance.graph == drive.world.graph then",
        "if true then",
        "unaffected routes stay steady through rebase and switch networks on the next leg or replan",
    ),
)


class JobDriveSpecTest(lua_spec.Lua54SpecCase):
    """Check the real module on each runtime and the planted defects on the first Lua 5.1 runtime."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "job_drive_spec.lua"
    MODULES = (LUA / "Units.lua", LUA / "RoadGraph.lua", LUA / "Guidance.lua", LUA / "GameCargo.lua", DRIVE)
    MUTATED = DRIVE
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: DEFECTS
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: DEFECTS


if __name__ == "__main__":
    unittest.main()

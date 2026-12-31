# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the job drive spec on installed Lua runtimes and require named failures for planted defects."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

import lua_spec

LUA = lua_spec.ROOT / "lua" / "bullshift"
DRIVE = LUA / "JobDrive.lua"

# Each row names the defect, its anchor, its replacement and the case that must fail.
DEFECTS = (
    (
        "count the first plan as a replan",
        "if drive.leg.hadPlan then",
        "if true then",
        "the first road plan on retry does not count as a replan",
    ),
    (
        "forget a plan found on retry",
        "drive.leg.hadPlan = true",
        "",
        "a resize replaces a plan first found on retry",
    ),
    (
        "use heading on departure after a road refresh",
        "needPlan and target == drive.target and drive.leg ~= nil",
        "needPlan and target == drive.target",
        "leaving a rebased station ignores heading but a resize on the road uses it",
    ),
    (
        "ignore heading on resize",
        "needPlan and target == drive.target and drive.leg ~= nil",
        "false",
        "leaving a rebased station ignores heading but a resize on the road uses it",
    ),
    (
        "forget a station without prior road guidance on refresh",
        'if drive.phase ~= "done" then drive.hadLeg = true end',
        "",
        "leaving a rebased station uses wide access without a heading",
    ),
    (
        "count failed searches",
        "    if guidance then\n",
        "    if replan and not guidance and drive.leg then drive.leg.replans = drive.leg.replans + 1 end\n"
        "    if guidance then\n",
        "failed road searches after a refresh and movement never count",
    ),
    (
        "delivery and pickup amounts swapped",
        "delivery and report.aboard or report.left",
        "delivery and report.left or report.aboard",
        "pickup shows litres left and delivery shows litres aboard",
    ),
    (
        "invalid cargo accepted",
        "not amount(report.aboard)",
        "false",
        "the report carries valid litres aboard even at pickup",
    ),
    (
        "heading comparison reversed",
        "road.cosAngle < -0.5",
        "road.cosAngle > -0.5",
        "turn around overrides the next turn above 120 degrees until below 90",
    ),
    (
        "hysteresis removed",
        "drive.turnAround == true and road.cosAngle <= 0",
        "false",
        "turn around overrides the next turn above 120 degrees until below 90",
    ),
    (
        "station approach counts as route",
        "road.remaining <= 30",
        "road.remaining + drive.off <= 30",
        "turn around stops at thirty route metres even with a long station approach",
    ),
    (
        "teleport counted",
        "step and step <= MAX_STEP",
        "step",
        "a sixty metre jump is omitted and subsequent driving still counts",
    ),
    (
        "U-turn called a right turn",
        'u_turn = "bullshift_drive_u_turn"',
        'u_turn = "bullshift_drive_turn_right"',
        "a U-turn spells out the manoeuvre and distance in both languages",
    ),
    (
        "start guidance with the wide radius",
        "local options = { within = Guidance.DEFAULT_WITHIN }",
        "local options = { within = REACH }",
        "a live plan at 25 m wins without a wider search",
    ),
    (
        "skip the wide choice beside a detached stub",
        "not goal and planEntry",
        "reason == NO_ROAD and planEntry",
        "the Silo bearing leads to the main road past both detached stubs",
    ),
    (
        "keep the old leg active on approach",
        "if wide or replan or",
        "if replan or",
        "loading at the Silo retargets from the yard to the main road entry",
    ),
    (
        "limit retarget lookups to 25 m",
        "retarget and REACH or options",
        "retarget and Guidance.DEFAULT_WITHIN or options",
        "loading at the Silo retargets from the yard to the main road entry",
    ),
    (
        "skip the wide choice on replan",
        "not goal and planEntry",
        "not replan and not goal and planEntry",
        "a broken route replans to a road entry",
    ),
    (
        "stop short of the entry radius",
        "options.within = REACH",
        "options.within = REACH - 1",
        "the entry search includes 250 m and stops there",
    ),
    (
        "extend the entry radius",
        "options.within = REACH",
        "options.within = REACH + 1",
        "the entry search includes 250 m and stops there",
    ),
    (
        "point at the station during approach",
        "or drive.entry or target",
        "or target",
        "the Silo bearing leads to the main road past both detached stubs",
    ),
    (
        "count the initial approach twice",
        "remaining = total - hit.off",
        "remaining = total",
        "the Silo bearing leads to the main road past both detached stubs",
    ),
    (
        "omit the current approach distance",
        "metres = approach + drive.entry.remaining",
        "metres = drive.entry.remaining",
        "entry bearing and distance follow the driver without planning between retries",
    ),
    (
        "replan the entry every frame",
        "seconds >= drive.retry",
        "seconds >= (drive.entry and 0 or drive.retry)",
        "entry bearing and distance follow the driver without planning between retries",
    ),
    (
        "guide a short pickup to the road",
        "direct > hit.off + wide.off",
        "direct > hit.off",
        "the barn to Silo trip goes straight to the station",
    ),
    (
        "send a tied trip to the road",
        "direct > hit.off + wide.off",
        "direct >= hit.off + wide.off",
        "equal direct and off-road distances favour the station",
    ),
    (
        "hide disconnected roads",
        "wide or reason == NO_ROAD",
        "wide or reason ~= nil",
        "detached roads at both ends still show no route",
    ),
    (
        "retain the entry across a target change",
        "drive.entry = nil\n    local retarget",
        "if target == drive.target then drive.entry = nil end\n    local retarget",
        "a new target discards the previous entry",
    ),
    (
        "retain the entry when guidance takes over",
        "drive.entry = nil\n    local retarget",
        "local retarget",
        "a retry at exactly 25 m starts normal guidance and clears the entry",
    ),
    (
        "keep the old entry on rebase",
        "planLeg(drive, drive.target, drive.seen, true)",
        "if not drive.entry then planLeg(drive, drive.target, drive.seen, true) end",
        "rebase drops the entry on the old graph",
    ),
    (
        "retain the entry during loading",
        'drive.entry = nil\n        return { status = "direct" }',
        'if phase ~= "loading" then drive.entry = nil end\n        return { status = "direct" }',
        "loading clears the entry",
    ),
    (
        "retain the entry during unloading",
        'drive.entry = nil\n        return { status = "direct" }',
        'if phase ~= "unloading" then drive.entry = nil end\n        return { status = "direct" }',
        "unloading clears the entry",
    ),
    (
        "retain the entry on completion",
        "drive.entry = nil\n        return { status = phase",
        "return { status = phase",
        "completion clears the entry",
    ),
    (
        "defer clearing the stopped entry",
        "drive.stopped = true\n    drive.entry = nil",
        "drive.stopped = true",
        "stop clears the entry immediately",
    ),
    (
        "try a ninth component on retry",
        "MAX_COMPONENTS = 8",
        "MAX_COMPONENTS = 9",
        "a retry tries at most eight components twice at both ends",
    ),
    (
        "require the station to touch the road",
        "place, REACH)",
        "place, 1)",
        "silo stub leaves a route on the main road 43 m away",
    ),
    (
        "ignore a connected start past a nearer stub",
        "near and hit.off <= within",
        "near and hit.off == 0",
        "the driver starts on the connected road past a nearer stub",
    ),
    (
        "force every trip onto the first component",
        "if near and hit.off <= within then",
        "if id == 1 and near and hit.off <= within then",
        "both ends on a 19 m stub stay there",
    ),
    (
        "rank by projections alone",
        "road.hit.off + cost",
        "road.offset",
        "a shorter route beats smaller road offsets",
    ),
    (
        "omit the straight start",
        "road.hit.off + cost",
        "cost",
        "the driver offset counts in the total",
    ),
    (
        "prefer to on a tie",
        "first and not fromEnd",
        "not first and fromEnd",
        "equal totals prefer the from end before component number",
    ),
    (
        "prefer higher component",
        "road.id < component",
        "road.id > component",
        "equal totals and ends prefer the lower component number",
    ),
    (
        "extend station reach",
        "place, REACH)",
        "place, REACH + 1)",
        "only a common road within 250 m inclusive can win",
    ),
    (
        "stop at the first split component",
        "if goal then",
        "if not goal then break end if goal then",
        "a closed bridge forces the next component or no route",
    ),
    (
        "use a fixed goal for replanning",
        "Guidance.track(drive.guidance, seen.position, seen.heading, seconds, drive.world)",
        "Guidance.update(drive.guidance, seen.position, seen.heading, seconds)",
        "leaving the road reselects both ends after patience",
    ),
    (
        "keep the old final distance when the bridge closes",
        "= guidance, goal.off, nil, 1",
        "= guidance, drive.off or goal.off, nil, 1",
        "breaking a live route reselects both roads immediately",
    ),
    (
        "drop the initial heading",
        "if not retarget then options.heading = seen.heading end",
        "",
        "a single component preserves the original guidance fields",
    ),
    (
        "try a ninth component",
        "MAX_COMPONENTS = 8",
        "MAX_COMPONENTS = 9",
        "only eight components in combined offset order reach the planner",
    ),
    (
        "rank the shortlist by driver offset alone",
        "offset = hit.off + near.off",
        "offset = hit.off",
        "only eight components in combined offset order reach the planner",
    ),
    (
        "rank the shortlist by station offset alone",
        "offset = hit.off + near.off",
        "offset = near.off",
        "only eight components in combined offset order reach the planner",
    ),
    (
        "retain stale component labels after rebase",
        "drive.world = { graph = world.graph, index = world.index }",
        "drive.world = { graph = world.graph, index = drive.world.index }",
        "rebase uses the new graph labels beside a yard stub",
    ),
    (
        "try farthest components first",
        "a.offset < b.offset",
        "a.offset > b.offset",
        "only eight components in combined offset order reach the planner",
    ),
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
        "and drive.guidance and drive.guidance.graph == drive.world.graph then",
        "and drive.guidance then",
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
        "seen.heading, seconds, drive.world)",
        "seen.heading, seconds, drive.guidance)",
        "unaffected routes stay steady through rebase and switch networks on the next leg or replan",
    ),
)


class JobDriveSpecTest(lua_spec.Lua54SpecCase):
    """Check the real module on each runtime and the planted defects on the first Lua 5.1 runtime."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "job_drive_spec.lua"
    MODULES = (
        LUA / "Units.lua", LUA / "RoadGraph.lua", LUA / "RoadImport.lua", LUA / "Guidance.lua",
        LUA / "GameCargo.lua", DRIVE,
    )
    MUTATED = DRIVE
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: DEFECTS
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: DEFECTS

    def test_delivery_and_turn_texts(self) -> None:
        """The delivery, unloading and turn-around lines read as agreed in English and German."""
        root = ET.parse(lua_spec.ROOT / "mod" / "modDesc.xml")
        texts = (
            ("to_destination", "Deliver to %s · %s · %s l aboard", "Liefern an %s · %s · %s l geladen"),
            ("unloading", "Unload at %s · %s · %s l aboard", "Entladen bei %s · %s · %s l geladen"),
            ("turn_around", "Turn around", "Wenden"),
        )
        for key, english, german in texts:  # bound: three guidance lines
            with self.subTest(key=key):
                path = f"l10n/text[@name='bullshift_drive_{key}']"
                self.assertEqual(root.findtext(f"{path}/en"), english)
                self.assertEqual(root.findtext(f"{path}/de"), german)


if __name__ == "__main__":
    unittest.main()

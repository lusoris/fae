# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise the AutoDrive adapter and require a named failing case for each planted defect."""

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "fae"
DRIVER = SOURCE / "AutoDriveDriver.lua"

DEFECTS = (
    ("other selections not removed", "state:toggleFillTypeSelection(id)", "",
     "only the requested crop stays selected until stop"),
    ("blind stop", 'if type(active) ~= "boolean" then return false end', "",
     "unknown activity cannot authorize a stop"),
    ("no distance limit", "40 * 40", "math.huge", "missing distant or identical markers refuse"),
    ("automatic pickup", "state:setAutomaticPickupTarget(false)", "",
     "same mode still clears both automatic targets"),
    ("automatic unload", "state:setAutomaticUnloadTarget(false)", "",
     "same mode still clears both automatic targets"),
    ("helper handoff", "            state:setStartHelper(false)\n", "",
     "takeover transfers first and clears start helper immediately before one stop"),
    ("readback skipped", " or not ordered(trip)", "",
     "ignored fill and every changed order refuse and stop immediately"),
    ("stop later run", "if not trip.ended then", "if true then",
     "a later player run survives settling and sixty seconds of ticks"),
    ("blind restore", ' and state["get" .. field](state) == expected', "",
     "player loop counter and start helper changes survive stop"),
    ("endless trips", "state:setLoopCounter(trip.trips)", "state:setLoopCounter(0)",
     "whole trip sets a finite order and ends with the job open"),
)


class AutoDriveDriverSpecTest(lua_spec.LuaSpecCase):
    """Run the trip on each installed runtime and plant each defect on the first."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "auto_drive_driver_spec.lua"
    MODULES = (SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "Handover.lua",
               SOURCE / "AutoShell.lua", DRIVER)
    MUTATED = DRIVER
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects


if __name__ == "__main__":
    unittest.main()

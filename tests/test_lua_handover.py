# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Require real board transfers and a named failing case for each planted handover defect."""

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "fae"
HANDOVER = SOURCE / "Handover.lua"

# Defect, unique source text, replacement, case that must fail.
DEFECTS = (
    ("stale start accepted", "if held(h) then return copy(h.token)", "if true then return copy(h.token)",
     "claim lost inside start stops immediately without reassigning the job"),
    ("borrowed start token", "plan, copy(h.token)", "plan, h.token",
     "VS06 transfers precede start and stop and each call owns its token"),
    ("wrong driver fallback", "local driver = h.drivers[driverName]", "local driver = h.drivers.test",
     "wrong driver and every refusal before start leave records equal"),
    ("lost rollback epoch", "return nil, why, returned", "return nil, why",
     "failed start stops before returning a fresh player epoch"),
    ("poll beats manual", "seen and seen.manual == true", "false",
     "manual wins over ended even on a claimed job"),
    ("no handback", "Board.handBack(h.board, t.job, t.claimant, t.epoch)", "true",
     "giveBack revokes rights before stop and never reclaims"),
    ("reason discarded", "h.reason = why", "h.reason = nil",
     "every non-driving poll gives back and preserves the last reason"),
    ("refusal treated as stop", "ok and stopped == true", "ok",
     "stop retries exclude new trips and log once despite logger failure"),
    ("epoch ignored", " and job.claimEpoch == t.epoch", "",
     "cancel handoff removal and newer helper epoch stop without board writes"),
    ("finished still held", 'or job.state == "active"', 'or job.state == "active" or job.state == "finished"',
     "Haul finishes while driving and no tick reopens it"),
    ("bound leaves helper", "if epoch then return epoch end", "return epoch",
     "epoch exhaustion refuses begin and reopens on takeover or rollback"),
    ("release players", "name:sub(1, #HELPER) == HELPER", "true",
     "restore releases distinct helpers once and keeps players and finished jobs"),
    ("duplicate driver", " or h.drivers[name] then", " then",
     "idle never starts and registration requires a unique complete driver"),
)


class HandoverSpecTest(lua_spec.LuaSpecCase):
    """Run on installed 5.1 runtimes and exercise the mutations on the first runtime."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "handover_spec.lua"
    MODULES = (SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "Receipts.lua",
               SOURCE / "Haul.lua", HANDOVER)
    MUTATED = HANDOVER
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects


if __name__ == "__main__":
    unittest.main()

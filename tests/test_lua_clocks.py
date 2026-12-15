# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua clocks spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

CLOCKS = lua_spec.ROOT / "lua" / "fae" / "Clocks.lua"

# Each mutant plants one defect in Clocks.lua the spec must catch: (name, original text, replacement).
CLOCKS_MUTANTS = (
    (
        "arithmetic across domains",
        "    if from.domain ~= to.domain then\n",
        "    if false then\n",
    ),
    (
        "arithmetic across segments",
        "    if from.segment ~= to.segment then\n",
        "    if false then\n",
    ),
    (
        "time running back accepted",
        "    if to.seconds < from.seconds then\n",
        "    if false then\n",
    ),
    (
        "lease on the game clock",
        "    if deadline.domain ~= Clocks.MONOTONIC or now.domain ~= Clocks.MONOTONIC then\n",
        "    if false then\n",
    ),
    (
        "lease restored after a restart",
        "    if deadline.segment ~= now.segment then\n",
        "    if false then\n",
    ),
    (
        "lease expires a tick late",
        "return now.seconds >= deadline.seconds",
        "return now.seconds > deadline.seconds",
    ),
    (
        "due runs keep the old last run",
        "segment = lastRun.segment, seconds = seconds }",
        "segment = lastRun.segment, seconds = lastRun.seconds }",
    ),
    (
        "due runs round up",
        "math.floor((now.seconds - lastRun.seconds) / period)",
        "math.ceil((now.seconds - lastRun.seconds) / period)",
    ),
    (
        "due runs on another clock",
        "    if lastRun.domain ~= Clocks.GAME then\n",
        "    if false then\n",
    ),
    (
        "due runs miss the boundary the quotient rounds below",
        "    if (now.seconds - seconds) / period >= 1 then\n        -- the quotient rounded down",
        "    if false then\n        -- the quotient rounded down",
    ),
    (
        "due run stamp after now",
        "return math.min(lastRun.seconds + (due + 0.0) * period, now.seconds)",
        "return lastRun.seconds + (due + 0.0) * period",
    ),
    (
        "repeat call counts again past the stamp spacing",
        "    if (now.seconds - seconds) / period >= 1 then\n        -- near 7e19",
        "    if false then\n        -- near 7e19",
    ),
    (
        "due runs past the bound counted",
        "    if due > Clocks.MAX_DUE_RUNS then\n",
        "    if false then\n",
    ),
    (
        "due runs bound off by one",
        "if due > Clocks.MAX_DUE_RUNS then",
        "if due >= Clocks.MAX_DUE_RUNS then",
    ),
    ("zero period accepted", "period <= 0", "period < 0"),
    ("negative seconds accepted", "stamp.seconds < 0", "stamp.seconds < -1"),
    ("fractional segment accepted", " or math.floor(segment) ~= segment then", " then"),
    ("segment above the bound accepted", "segment > Clocks.MAX_SEGMENT or ", ""),
)


CLOCKS_CASES = {
    "arithmetic across domains": "elapsed refuses two domains: no arithmetic across clocks",
    "arithmetic across segments": "elapsed refuses stamps from two segments, after a reload or restart",
    "time running back accepted": "elapsed refuses a later stamp before the earlier one",
    "lease on the game clock": "a lease deadline or check on the game or observation clock is refused",
    "lease restored after a restart": "a lease from before a restart is not restored",
    "lease expires a tick late": "a lease expires exactly at its monotonic deadline, not before",
    "due runs keep the old last run": "a repeat call with the same time finds nothing due, so no run repeats",
    "due runs round up": "due runs at the period boundary: one just before is 0, at it is 1",
    "due runs on another clock": "due runs refuse a non-game clock, a bad period and time running back",
    "due runs miss the boundary the quotient rounds below":
        "a fractional period counts the run at a boundary the quotient rounds below, then nothing repeats",
    "due run stamp after now": "the last due run is never after now, so the repeat call is not refused",
    "repeat call counts again past the stamp spacing":
        "a period shorter than the spacing of game seconds near now is refused, not counted again",
    "due runs past the bound counted":
        "more due runs than a double counts exactly are refused; the bound itself is counted",
    "due runs bound off by one": "more due runs than a double counts exactly are refused; the bound itself is counted",
    "zero period accepted": "due runs refuse a non-game clock, a bad period and time running back",
    "negative seconds accepted": "stamp refuses an unknown domain, a bad segment and bad seconds",
    "fractional segment accepted": "stamp refuses an unknown domain, a bad segment and bad seconds",
    "segment above the bound accepted": "stamp refuses an unknown domain, a bad segment and bad seconds",
}


class ClocksSpecTest(lua_spec.LuaSpecCase):
    """The clocks spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "clocks_spec.lua"
    MODULES = (CLOCKS,)
    MUTATED = CLOCKS
    MUTANTS = CLOCKS_MUTANTS
    MUTANT_CASES = CLOCKS_CASES


if __name__ == "__main__":
    unittest.main()

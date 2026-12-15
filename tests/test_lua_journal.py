# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua journal spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

JOURNAL = lua_spec.ROOT / "lua" / "fae" / "Journal.lua"

# Each mutant plants one defect in Journal.lua the spec must catch: (name, original text, replacement).
JOURNAL_MUTANTS = (
    (
        "duplicate makes a new entry",
        "        return earlier.state\n",
        "        journal.entries[entry.id] = stored\n        return stored.state\n",
    ),
    (
        "conflict accepted",
        "        if not samePayload(earlier, stored) then\n",
        "        if false then\n",
    ),
    (
        "changed payload value unnoticed",
        "        if b.payload[key] ~= value then\n",
        "        if false then\n",
    ),
    (
        "added payload field unnoticed",
        "        if a.payload[key] == nil then\n",
        "        if false then\n",
    ),
    ("changed operation unnoticed", "a.operation ~= b.operation or ", ""),
    ("changed tolerance unnoticed", " or a.tolerance ~= b.tolerance then", " then"),
    (
        "answer to an answered entry",
        '    if entry.state ~= "requested" then\n',
        "    if false then\n",
    ),
    (
        "no change read as an effect",
        "    if math.abs(change) <= tolerance then\n        return nil",
        "    if false then\n        return nil",
    ),
    (
        "concurrent change attributed",
        "    if observed.concurrent then\n",
        "    if false then\n",
    ),
    (
        "wrong direction attributed",
        "    if change < 0 or change > quantity + tolerance then\n",
        "    if change > quantity + tolerance then\n",
    ),
    (
        "too much attributed",
        "    if change < 0 or change > quantity + tolerance then\n",
        "    if change < 0 then\n",
    ),
    (
        "partial read as full",
        "    if change < quantity - tolerance then\n",
        "    if false then\n",
    ),
    (
        "partial boundary moved",
        "    if change < quantity - tolerance then\n",
        "    if change <= quantity - tolerance then\n",
    ),
    (
        "coherence ignored",
        'return observed.coherent and "verified" or "effect_observed"',
        'return "verified"',
    ),
    (
        "unit mismatch accepted",
        "    if observed.unit ~= entry.unit then\n",
        "    if false then\n",
    ),
    (
        "verified entry observed again",
        "local OBSERVABLE = { requested = true,",
        "local OBSERVABLE = { verified = true, requested = true,",
    ),
    (
        "effect after a refusal ignored",
        "accepted = true, rejected = true, effect_observed",
        "accepted = true, effect_observed",
    ),
    (
        "accepted entry repeated",
        '    if entry.state == "rejected" then\n        return true',
        '    if entry.state == "rejected" or entry.state == "accepted" then\n        return true',
    ),
    (
        "accepted entry resumes after a reload",
        'accepted = "ambiguous", rejected',
        'accepted = "accepted", rejected',
    ),
    (
        "records of another scope loaded",
        "    if records.scope ~= scope then\n",
        "    if false then\n",
    ),
    (
        "tolerance at the quantity accepted",
        "expect.tolerance >= expect.quantity then",
        "expect.tolerance > expect.quantity then",
    ),
)


class JournalSpecTest(lua_spec.LuaSpecCase):
    """The journal spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "journal_spec.lua"
    MODULES = (JOURNAL,)
    MUTATED = JOURNAL
    MUTANTS = JOURNAL_MUTANTS


if __name__ == "__main__":
    unittest.main()

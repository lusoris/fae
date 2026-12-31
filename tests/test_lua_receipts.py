# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the receipts spec on installed Lua runtimes and require each planted defect to fail its named case."""

from __future__ import annotations

import unittest

import lua_spec

RECEIPTS = lua_spec.ROOT / "lua" / "bullshift" / "Receipts.lua"

# Each mutant plants one defect in Receipts.lua (name, original text, replacement).
RECEIPTS_MUTANTS = (
    ("tolerance ignored", "if moved <= entry.tolerance then", "if moved <= 0 then"),
    ("wrong direction accepted", "if moved <= entry.tolerance then", "if math.abs(moved) <= entry.tolerance then"),
    ("tolerance boundary disputed", "math.abs(change - moved) >", "math.abs(change - moved) >="),
    ("larger change credited", "math.min(moved, change)", "math.max(moved, change)"),
    ("mismatch counted", '"mismatch", 0.0', '"mismatch", moved'),
    ("dispute lost", "disputed = disputed + 1", "disputed = disputed + 0"),
    ("observed called verified", '"observed", moved', '"verified", moved'),
    (
        "duplicate stored twice",
        "        return replay(earlier, given)",
        "        ledger.entries[#ledger.entries + 1] = earlier\n        return replay(earlier, given)",
    ),
    ("conflict accepted", "if earlier[key] ~= given[key] then", "if false then"),
    (
        "missing field ignored",
        "if earlier[key] ~= given[key] then",
        "if given[key] and earlier[key] ~= given[key] then",
    ),
    ("station balance", "aboard = aboard + moved", "aboard = aboard + entry.quantity"),
    ("credited loss", "aboard - moved", "aboard - entry.quantity"),
    ("over-unload accepted", "elseif entry.quantity - job.aboard > entry.tolerance then", "elseif false then"),
    ("negative remainder", "math.max(0.0, loaded - delivered)", "loaded - delivered"),
    ("giveBack counted as delivery", 'if entry.kind == "giveBack" then', "if false then"),
    ("cargo ignored", " or job.cargo ~= entry.cargo", ""),
    ("unit ignored", "job.unit ~= entry.unit or ", ""),
    ("scope ignored", "if records.scope ~= scope then", "if false then"),
    ("derived quantity trusted", " or given.quantity ~= entry.quantity", ""),
    ("derived state trusted", "given.state ~= entry.state or ", ""),
    ("duplicate saved id loaded", 'return nil, "duplicate saved id"', "return earlier"),
    ("unknown field loaded", "if not FIELDS[key] and not (saved", "if false and not (saved"),
    ("named list key ignored", "for _ in pairs(records.entries)", "for _ in ipairs(records.entries)"),
    ("non-finite reading", " or value ~= value", ""),
    ("fractional epoch", " or value ~= math.floor(value)", ""),
    ("metatable accepted", " or getmetatable(value) ~= nil", ""),
    ("receipt limit exceeded", "#ledger.entries >= MAX_RECEIPTS", "#ledger.entries > MAX_RECEIPTS"),
    ("latest instead of highest", "digits > previous", "digits ~= previous"),
    ("returned receipt aliases storage", "return copyReceipt(entry), result", "return entry, result"),
    ("negative overflow", "math.abs(loaded) == math.huge", "loaded == math.huge"),
)

RECEIPTS_LUA54_MUTANTS = (
    (
        "integer subtraction before conversion",
        "(entry.placeBefore + 0.0) - entry.placeAfter",
        "entry.placeBefore - entry.placeAfter",
    ),
)

BOUNDARY = "the smaller change wins at both tolerance boundaries without rewriting evidence"
NO_EFFECT = "no effect, tolerance-sized movement and wrong direction leave no receipt"
DISPUTES = "mismatches are disputes only, including a place moving the wrong way"
CONFLICT = "the same id conflicts on each other caller field and on missing readings"
CUSTODY = "over-unload and excess giveBack are refused beyond tolerance and clamped at the boundary"
SHAPE = "strict load refuses bad scope, shape, keys, gaps, duplicate ids and malformed rows"
DERIVED = "reload recomputes both derived fields and enforces custody in order"
INVALID = "invalid numbers, text, kind, unknown fields and incomplete readings are refused"
COPIES = "duplicates and returned copies cannot change the stored receipt"
UNITS = "one cargo and unit per job also bind disputed transfers"

RECEIPTS_CASES = {
    "tolerance ignored": NO_EFFECT,
    "wrong direction accepted": NO_EFFECT,
    "tolerance boundary disputed": BOUNDARY,
    "larger change credited": BOUNDARY,
    "mismatch counted": DISPUTES,
    "dispute lost": DISPUTES,
    "observed called verified": "a selling point without stock gives an observed receipt",
    "duplicate stored twice": COPIES,
    "conflict accepted": CONFLICT,
    "missing field ignored": CONFLICT,
    "station balance": "saved short loads allow a full unload without changing credited totals",
    "credited loss": "unloads and returns spend the full carrier loss",
    "over-unload accepted": CUSTODY,
    "negative remainder": CUSTODY,
    "giveBack counted as delivery": "a giveBack reduces net loads and leaves deliveries intact",
    "cargo ignored": UNITS,
    "unit ignored": UNITS,
    "scope ignored": SHAPE,
    "derived quantity trusted": DERIVED,
    "derived state trusted": DERIVED,
    "duplicate saved id loaded": SHAPE,
    "unknown field loaded": SHAPE,
    "named list key ignored": SHAPE,
    "non-finite reading": INVALID,
    "fractional epoch": INVALID,
    "metatable accepted": "metatables are refused before reading ledger, transfer, save, list or row",
    "receipt limit exceeded": "receipt 10000 fits, duplicates still work and receipt 10001 is refused",
    "latest instead of highest": "record order and decimal job numbers survive gaps, custom ids and reload",
    "returned receipt aliases storage": COPIES,
    "negative overflow": "arithmetic uses floats and refuses overflowing totals",
    "integer subtraction before conversion": "arithmetic uses floats and refuses overflowing totals",
}


class ReceiptsSpecTest(lua_spec.Lua54SpecCase):
    """The receipts spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "receipts_spec.lua"
    MODULES = (RECEIPTS,)
    MUTATED = RECEIPTS
    MUTANTS = RECEIPTS_MUTANTS
    LUA54_MUTANTS = RECEIPTS_LUA54_MUTANTS
    MUTANT_CASES = RECEIPTS_CASES


if __name__ == "__main__":
    unittest.main()

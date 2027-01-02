# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua journal spec under each installed runtime, Lua 5.4 included; prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

JOURNAL = lua_spec.ROOT / "lua" / "bullshift" / "Journal.lua"

# Each mutant plants one defect in Journal.lua the spec must catch: (name, original text, replacement).
JOURNAL_MUTANTS = (
    (
        "duplicate makes a new entry",
        "        return earlier.state\n",
        "        journal.entries[entry.id] = stored\n        return stored.state\n",
    ),
    (
        "conflict accepted",
        "        if not samePayload(earlier, stored) or earlier.repeats ~= stored.repeats then\n",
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
        '    if entry.state == "rejected" then\n',
        '    if entry.state == "rejected" or entry.state == "accepted" then\n',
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
        "effect seen without a coherent capture called uncertain",
        ' or entry.state == "effect_observed" then',
        " then",
    ),
    (
        "tolerance of half the quantity accepted",
        "expect.tolerance >= expect.quantity - expect.tolerance then",
        "expect.tolerance > expect.quantity - expect.tolerance then",
    ),
    (
        "tolerance above half the quantity accepted",
        "expect.tolerance >= expect.quantity - expect.tolerance then",
        "expect.tolerance >= expect.quantity then",
    ),
    ("journal metatable read", 'metatableProblem(journal, "journal")', "nil"),
    ("entry metatable read", 'metatableProblem(entry, "entry")', "nil"),
    ("expect metatable read", 'metatableProblem(given, "entry expect")', "nil"),
    ("payload metatable read", 'metatableProblem(payload, "payload")', "nil"),
    ("observation metatable read", 'metatableProblem(observed, "observed")', "nil"),
    ("saved table metatable read", 'metatableProblem(records, "records")', "nil"),
    ("saved list metatable accepted", 'metatableProblem(records.entries, "records entries")', "nil"),
    ("saved record metatable read", 'metatableProblem(record, "record " .. index)', "nil"),
    ("id read by tostring", "shown(id)", "tostring(id)"),
    ("payload key read by tostring", '"payload field " .. shown(key)', '"payload field " .. tostring(key)'),
    ("observed unit read by tostring", "shown(observed.unit)", "tostring(observed.unit)"),
    ("saved scope read by tostring", "shown(records.scope)", "tostring(records.scope)"),
    (
        "damaged saved list accepted",
        'listLength(records.entries, "records entries")',
        "#records.entries",
    ),
    (
        "gap in the saved list accepted",
        "        if list[index] == nil then\n",
        "        if false then\n",
    ),
    (
        "ambiguous entry loads as rejected",
        'partial = "partial", ambiguous = "ambiguous" }',
        'partial = "partial", ambiguous = "rejected" }',
    ),
    (
        "effect_observed entry loads as verified",
        'effect_observed = "effect_observed", verified',
        'effect_observed = "verified", verified',
    ),
    (
        "partial entry loads as verified",
        'partial = "partial", ambiguous',
        'partial = "verified", ambiguous',
    ),
    (
        "caller's payload table kept",
        "payload = payload, quantity = expect.quantity",
        "payload = entry.payload, quantity = expect.quantity",
    ),
    (
        "stored payload table saved",
        "operation = entry.operation, payload = copyPayload(entry.payload),",
        "operation = entry.operation, payload = entry.payload,",
    ),
    (
        "concurrent change without a net change ignored",
        "    if observed.concurrent then\n",
        "    if observed.concurrent and math.abs(change) > tolerance then\n",
    ),
    (
        "saved entries unsorted",
        "        return a.id < b.id\n",
        "        return false\n",
    ),
    (
        "flag of another type accepted",
        '        if type(flag) ~= "boolean" then\n',
        "        if false then\n",
    ),
    (
        "repeat of an entry that is not rejected accepted",
        '    if requireRejected and prior.state ~= "rejected" then\n',
        "    if false then\n",
    ),
    (
        "second retry of one entry accepted",
        "    if prior.repeatedBy ~= nil then\n",
        "    if false then\n",
    ),
    (
        "retry with another request accepted",
        "    if not samePayload(prior, entry) then\n",
        "    if false then\n",
    ),
    (
        "retry of the own id accepted",
        "    if repeats == id then\n",
        "    if false then\n",
    ),
    (
        "malformed repeats accepted",
        "    if not isText(repeats) then\n",
        "    if false then\n",
    ),
    (
        "repeats read by tostring",
        "shown(repeats)",
        "tostring(repeats)",
    ),
    (
        "unknown link accepted",
        '    if prior == nil then\n        return "no entry " .. entry.repeats .. " to repeat"\n    end',
        "    if prior == nil then\n        return nil\n    end",
    ),
    (
        "mayRepeat ignores a recorded retry",
        "    if entry.repeatedBy ~= nil then\n",
        "    if false then\n",
    ),
    (
        "changed repeats unnoticed",
        " or earlier.repeats ~= stored.repeats",
        "",
    ),
    (
        "link not saved",
        "repeats = entry.repeats, state = entry.state",
        "state = entry.state",
    ),
    (
        "link not restored",
        "    problem = loadLinks(journal, loaded, savedStates, count)\n",
        "    problem = nil\n",
    ),
    (
        "loop of links accepted",
        "        if hasRepeatLoop(journal.entries, entry, count) then\n",
        "        if false then\n",
    ),
    (
        "twice-saved entry accepted",
        "    if journal.entries[stored.id] ~= nil then\n",
        "    if false then\n",
    ),
    (
        "empty payload key accepted",
        "        if not isText(key) or (",
        '        if type(key) ~= "string" or (',
    ),
    (
        "negative infinity accepted",
        " and value ~= -math.huge",
        "",
    ),
    (
        "earlier attempts ignored by mayRepeat",
        "        problem = repeatChainProblem(journal, entry)\n",
        "        problem = nil\n",
    ),
    (
        "earlier attempts ignored by request",
        "        local chainProblem = repeatChainProblem(journal, prior)\n",
        "        local chainProblem = nil\n",
    ),
    (
        "only the direct parent read",
        "        cursor = prior.repeats\n",
        "        return nil\n",
    ),
    (
        "saved link to an in-flight entry accepted",
        "            if IN_FLIGHT[targetState] then\n",
        "            if false then\n",
    ),
    (
        "saved link to a requested entry accepted",
        "IN_FLIGHT = { requested = true,",
        "IN_FLIGHT = {",
    ),
    (
        "saved link to an accepted entry accepted",
        "IN_FLIGHT = { requested = true, accepted = true }",
        "IN_FLIGHT = { requested = true }",
    ),
)

# Defects only a runtime with an integer subtype shows.
JOURNAL_LUA54_MUTANTS = (
    (
        "integer quantity",
        "quantity = finite(given.quantity)",
        "quantity = isFinite(given.quantity) and given.quantity or nil",
    ),
    (
        "integer tolerance",
        "tolerance = finite(given.tolerance)",
        "tolerance = isFinite(given.tolerance) and given.tolerance or nil",
    ),
    (
        "integer change",
        "= finite(observed.change), entry.quantity",
        "= observed.change, entry.quantity",
    ),
)

# The spec case each planted defect must fail.
JOURNAL_CASES = {
    "duplicate makes a new entry":
        "the same id with the same request is an idempotent duplicate (VS07)",
    "conflict accepted":
        "the same id with another payload, operation or expected effect is a conflict (VS07)",
    "changed payload value unnoticed":
        "the same id with another payload, operation or expected effect is a conflict (VS07)",
    "added payload field unnoticed":
        "the same id with another payload, operation or expected effect is a conflict (VS07)",
    "changed operation unnoticed":
        "the same id with another payload, operation or expected effect is a conflict (VS07)",
    "changed tolerance unnoticed":
        "the same id with another payload, operation or expected effect is a conflict (VS07)",
    "answer to an answered entry":
        "accept and reject answer a requested entry only",
    "no change read as an effect":
        "no observed change leaves the entry as it was: a lost acknowledgement is not a failure",
    "concurrent change attributed":
        "a concurrent change, the wrong direction or more than expected make the entry ambiguous",
    "wrong direction attributed":
        "a concurrent change, the wrong direction or more than expected make the entry ambiguous",
    "too much attributed":
        "a concurrent change, the wrong direction or more than expected make the entry ambiguous",
    "partial read as full":
        "a smaller change is partial and a later full observation completes it",
    "partial boundary moved":
        "tolerance boundaries: quantity less tolerance is the full effect, the tolerance itself is no effect",
    "coherence ignored":
        "the expected change without a coherent capture is only effect_observed until a coherent one",
    "unit mismatch accepted":
        "an observation in another unit is refused: volume and mass are not equated",
    "verified entry observed again":
        "observe refuses a malformed observation and a verified entry",
    "effect after a refusal ignored":
        "a rejected command may be repeated under a new id, unless its effect shows up after all",
    "accepted entry repeated":
        "an accepted command is not an effect: it may not be repeated",
    "accepted entry resumes after a reload":
        "fromRecords loads requested and accepted entries as ambiguous, so nothing resumes after a reload",
    "records of another scope loaded":
        "fromRecords refuses another scope, a bad state, a malformed or twice-saved entry",
    "effect seen without a coherent capture called uncertain":
        "the expected change without a coherent capture is only effect_observed until a coherent one",
    "tolerance of half the quantity accepted":
        "request refuses a malformed entry or journal",
    "tolerance above half the quantity accepted":
        "request refuses a malformed entry or journal",
    "journal metatable read":
        "every journal function refuses metatables on each table argument",
    "entry metatable read":
        "every journal function refuses metatables on each table argument",
    "expect metatable read":
        "a nested table with a metatable is refused without reading it",
    "payload metatable read":
        "a nested table with a metatable is refused without reading it",
    "observation metatable read":
        "every journal function refuses metatables on each table argument",
    "saved table metatable read":
        "every journal function refuses metatables on each table argument",
    "saved list metatable accepted":
        "a saved entries list with a metatable is refused, never loaded as an empty journal",
    "saved record metatable read":
        "a nested table with a metatable is refused without reading it",
    "id read by tostring":
        "a table used as an id, payload key, unit or scope is named by its type",
    "payload key read by tostring":
        "a table used as an id, payload key, unit or scope is named by its type",
    "observed unit read by tostring":
        "a table used as an id, payload key, unit or scope is named by its type",
    "saved scope read by tostring":
        "a table used as an id, payload key, unit or scope is named by its type",
    "damaged saved list accepted":
        "fromRecords refuses a damaged entries list instead of dropping its entries",
    "gap in the saved list accepted":
        "fromRecords refuses a damaged entries list instead of dropping its entries",
    "ambiguous entry loads as rejected":
        "effect_observed, partial and ambiguous entries keep their state over a reload",
    "effect_observed entry loads as verified":
        "effect_observed, partial and ambiguous entries keep their state over a reload",
    "partial entry loads as verified":
        "effect_observed, partial and ambiguous entries keep their state over a reload",
    "caller's payload table kept":
        "the journal keeps and saves copies of a payload",
    "stored payload table saved":
        "the journal keeps and saves copies of a payload",
    "concurrent change without a net change ignored":
        "a concurrent change makes the entry ambiguous even when the quantity did not move",
    "saved entries unsorted":
        "toRecords saves every entry sorted by id with its request and state",
    "flag of another type accepted":
        "observe refuses a coherent or concurrent flag that is not a boolean",
    "repeat of an entry that is not rejected accepted":
        "request refuses repeats when the target is not rejected or carries another request",
    "second retry of one entry accepted":
        "a chain of retries must name the latest rejected attempt",
    "retry with another request accepted":
        "request refuses repeats when the target is not rejected or carries another request",
    "retry of the own id accepted":
        "request refuses repeats with a bad type, a metatable, its own id or an unknown id",
    "malformed repeats accepted":
        "request refuses repeats with a bad type, a metatable, its own id or an unknown id",
    "repeats read by tostring":
        "request refuses repeats with a bad type, a metatable, its own id or an unknown id",
    "unknown link accepted":
        "request refuses repeats with a bad type, a metatable, its own id or an unknown id",
    "mayRepeat ignores a recorded retry":
        "a retry with repeats closes mayRepeat on the rejected entry even while the retry is uncertain (VS07)",
    "changed repeats unnoticed":
        "a retry duplicate stays idempotent while a changed or missing repeats is a conflict",
    "link not saved":
        "toRecords saves repeats and fromRecords restores the link even when the retry sorts first",
    "link not restored":
        "toRecords saves repeats and fromRecords restores the link even when the retry sorts first",
    "loop of links accepted":
        "fromRecords refuses an invalid, duplicate, mismatched or looping saved repeats link",
    "twice-saved entry accepted":
        "fromRecords refuses another scope, a bad state, a malformed or twice-saved entry",
    "empty payload key accepted":
        "missing fields, negative infinity, empty journals and non-table records are handled cleanly",
    "negative infinity accepted":
        "missing fields, negative infinity, empty journals and non-table records are handled cleanly",
    "integer quantity":
        "quantity, tolerance and change at the integer limits do not wrap",
    "integer tolerance":
        "quantity, tolerance and change at the integer limits do not wrap",
    "integer change":
        "quantity, tolerance and change at the integer limits do not wrap",
    "earlier attempts ignored by mayRepeat":
        "a late observation on a repeated entry closes mayRepeat and request on its retry",
    "earlier attempts ignored by request":
        "a late observation on a repeated entry closes mayRepeat and request on its retry",
    "only the direct parent read":
        "a chain of four closes retries when only the first attempt left rejected",
    "saved link to an in-flight entry accepted":
        "fromRecords refuses a saved repeats link to a requested or accepted entry",
    "saved link to a requested entry accepted":
        "fromRecords refuses a saved repeats link to a requested or accepted entry",
    "saved link to an accepted entry accepted":
        "fromRecords refuses a saved repeats link to a requested or accepted entry",
}


class JournalSpecTest(lua_spec.Lua54SpecCase):
    """The journal spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "journal_spec.lua"
    MODULES = (JOURNAL,)
    MUTATED = JOURNAL
    MUTANTS = JOURNAL_MUTANTS
    LUA54_MUTANTS = JOURNAL_LUA54_MUTANTS
    MUTANT_CASES = JOURNAL_CASES


if __name__ == "__main__":
    unittest.main()

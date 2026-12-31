# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Exercise Haul with real custody and ledger rules and require each mutant to fail its named case."""

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
HAUL = SOURCE / "Haul.lua"

# Defect, unique source text, replacement, case that must fail.
DEFECTS = (
    ("closing reading dropped", "rebase(haul, prior or seen)", "rebase(haul, seen)",
     "a direct handover delivers all 6000 litres"),
    ("open job bridged", " or closing.epoch ~= job.handoffFrom", "",
     "reclaim by another holder discards the closing reading"),
    ("handover gap ignored", "or seconds > gap then", "then",
     "handover requires the same trailer carrier and timely reading"),
    ("handover chain ignored", "if seen.chain ~= haul.last.chain or",
     "if not changed and seen.chain ~= haul.last.chain or",
     "handover requires the same trailer carrier and timely reading"),
    ("handover station ignored", "if before and before.name == place(seen, kind).name then return prior end",
     "return prior", "handover needs the same station at the same end and no ground tipping"),
    ("uncovered cargo allowed", "return excess <= haul.tolerance", "return true",
     "direct delivery needs coverage for every trailer"),
    ("shares pooled across trailers", "local share = assigned[id] or 0", "local share = job.loaded",
     "direct delivery needs coverage for every trailer"),
    ("exact tolerance refused", "excess <= haul.tolerance", "excess < haul.tolerance",
     "direct delivery needs coverage for every trailer"),
    ("tolerance per trailer", "excess + math.max(0, held - share)", "math.max(excess, held - share)",
     "direct delivery allows one tolerance for the whole unload"),
    ("missing cargo offsets excess", "math.max(0, held - share)", "held - share",
     "direct delivery needs coverage for every trailer"),
    ("missing sample covered", "not seen or haul.job ~= job.id then return false",
     "not seen or haul.job ~= job.id then return true", "direct delivery needs coverage for every trailer"),
    ("attribution ignored", "math.min(assigned[id] or 0, held)", "held",
     "replacement trailer cannot spend the original load"),
    ("foreign unload accepted", "loss > (assigned[id] or 0) + haul.tolerance", "false",
     "each trailer covers its own unload and return"),
    ("rounding refused", "(assigned[id] or 0) + haul.tolerance", "(assigned[id] or 0)",
     "two uneven loads unload in one go despite rounding"),
    ("open transfer skips gap", "if seconds > haul.gap then", "if not wasOpen and seconds > haul.gap then",
     "a gap after an open load requires a destination baseline"),
    ("rounded custody exceeds cap", "    loaded = normalise(loaded, delivered, job.quantity)\n", "",
     "fractional unloads preserve custody after overfill"),
    ("gap ignored", "seconds > haul.gap", "false",
     "a gap without a matching baseline skips the change and rebases once"),
    ("borrowed stock", "source = station(reading.source)", "source = reading.source",
     "readings retain their values when the caller reuses tables"),
    ("exact finish only", "delivered >= job.quantity - 0.5", "delivered >= job.quantity",
     "finishing allows half a litre of rounding"),
    ("chain ignored", "seen.chain ~= haul.last.chain or ", "",
     "hitching and unhitching never transfer cargo"),
    ("ground ignored", 'haul.kind ~= "load" and haul.ground', "false",
     "ground in any downward step blocks the whole receipt"),
    ("initial ground ignored", "haul.base.ground or ", "",
     "ground at the start of a short tip blocks delivery"),
    ("base creeping", "haul.kind = kind\n", "haul.kind = kind\n    else haul.base = seen\n",
     "slow steps accumulate against the settled base"),
    ("flush without receipt", "        count(haul, board, job)\n", "",
     "flush splits a continuous load without duplication"),
    ("start missing", "ok, problem = Board.start(board, job.id, entry.claimant, entry.epoch)", "ok = true",
     "a full drive records both changes and finishes"),
    ("unload never starts", 'entry.kind ~= "giveBack"', 'entry.kind == "load"',
     "unload completing a claimed job starts and finishes it"),
    ("custody not capped", "entry.carrierAfter, job.quantity - delivered", "entry.carrierAfter",
     "overfill caps custody only"),
    ("preclaim cargo counted", "math.min(totals.onCarrier, litres, aboard)", "litres",
     "cargo before claim and remote changes never count as loads"),
    ("epoch ignored", " or haul.epoch ~= job.claimEpoch", "",
     "fresh claim resets pending measurements and refreshes custody before start"),
    ("delivery rolled back", "math.max(prior.delivered,", "math.max(0,",
     "fresh claim resets pending measurements and refreshes custody before start"),
    ("settle too early", "haul.settle - 1e-9", "haul.settle - 0.1",
     "a partial unload leaves the rest aboard"),
    ("turn missed", " or reversed then", " then",
     "turning immediately returns cargo to the source"),
    ("dispute accepted", 'entry.state == "mismatch"', "false",
     "stock disagreement stays disputed"),
    ("refusal silent", 'haul.notice = "bullshift_haul_refused"', "haul.notice = nil",
     "refused unload logs once and rebases"),
    ("board refusal silent", 'pcall(haul.log, "BullShift: board refused "', 'pcall(print, "BullShift: board refused "',
     "board refusal retains the ledger and logs the reason"),
    ("finish missing", "return Board.finish(board, job.id, entry.claimant, entry.epoch)", "return true",
     "two trips accumulate deliveries"),
    ("tolerance inclusive", "math.abs(change) > haul.tolerance", "math.abs(change) >= haul.tolerance",
     "tolerance and settling options include their boundaries"),
    ("one-sided stock", " and after.stock ~= nil", "",
     "either missing stock makes the receipt observed"),
    ("new chain endpoint", "Haul.flush(haul, board, job)\n        rebase(haul, seen)",
     "haul.last = seen\n        Haul.flush(haul, board, job)\n        rebase(haul, seen)",
     "chain switch closes at the old endpoint"),
)


class HaulSpecTest(lua_spec.LuaSpecCase):
    """Run the Lua cases on installed 5.1 runtimes and check mutations on the first runtime."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "haul_spec.lua"
    MODULES = (SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "Receipts.lua", HAUL)
    MUTATED = HAUL
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects


if __name__ == "__main__":
    unittest.main()

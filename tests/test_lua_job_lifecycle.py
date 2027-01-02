# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the job lifecycle spec and its planted defects on Lua 5.1 runtimes and Lua 5.4 when installed."""

from __future__ import annotations

import unittest

import lua_spec

MODULE = lua_spec.ROOT / "lua" / "bullshift" / "JobLifecycle.lua"

# Each mutant plants one defect the spec must catch: (name, original text, replacement).
LIFECYCLE_MUTANTS = (
    ("stale epoch accepted", "    if epoch ~= job.claimEpoch then", "    if false then"),
    ("start skips custody", " or startCustodyProblem(job, name)", ""),
    ("start refuses current custody", "job.custodyEpoch < job.claimEpoch", "job.custodyEpoch <= job.claimEpoch"),
    ("start checks custody before epoch",
     "holderProblem(job, claimant, epoch) or startCustodyProblem(job, name)",
     "startCustodyProblem(job, name) or holderProblem(job, claimant, epoch)"),
    ("second claim allowed", "claim = { from = { open = true }",
     "claim = { from = { open = true, claimed = true }"),
    ("claim keeps the epoch", "    job.claimEpoch = job.claimEpoch + 1\n", ""),
    ("cancel keeps the claimant", "        job.claimant = nil\n", ""),
    ("finish from claimed", "finish = { from = { active = true }",
     "finish = { from = { active = true, claimed = true }"),
    ("zero quantity accepted", "spec.quantity <= 0", "spec.quantity < 0"),
    ("open record with claimant loads", " or (not held and record.claimant ~= nil) then", " then"),
    ("held record without claimant loads", "if (held and not isText(record.claimant)) or ", "if "),
    ("open record released without a claim loads",
     "if record.state == JobLifecycle.OPEN and released ~= (record.claimEpoch > 0) then", "if false then"),
    ("shallow job check", "local problem = fieldProblem(job) or stateProblem(job) or custodyProblem(job)\n",
     "local problem = not isText(job.id) and \"job id must be text\" or nil\n"),
    ("non-job argument indexed", "    local problem = jobProblem(job) or transitionProblem(job, \"claim\")\n",
     "    local problem = transitionProblem(job, \"claim\")\n"),
    ("non-job argument indexed by a holder transition", "jobProblem(job) or transitionProblem(job, name)",
     "transitionProblem(job, name)"),
    ("non-job argument copied by toRecord", "toRecord(job)\n    local problem = jobProblem(job)\n",
     "toRecord(job)\n    local problem = nil\n"),
    ("exhausted epoch reissued", "    if job.claimEpoch >= JobLifecycle.MAX_EPOCH then\n", "    if false then\n"),
    ("loaded epoch above the bound accepted", "    if record.claimEpoch > JobLifecycle.MAX_EPOCH then\n",
     "    if false then\n"),
    ("unknown release reason loads", "not RELEASE_REASONS[record.releaseReason]", "false"),
    ("table with a metatable read", "    if getmetatable(spec) ~= nil then\n", "    if false then\n"),
    ("state shown through its metamethod", "describe(record.state)", "tostring(record.state)"),
    ("claimant shown through its metamethod", '", not " .. describe(claimant)', '", not " .. tostring(claimant)'),
    ("epoch shown through its metamethod", '"claim epoch " .. describe(epoch)', '"claim epoch " .. tostring(epoch)'),
    ("hand off keeps the old epoch", '    return issueEpoch(job, nextClaimant, "handoff")\n',
     "    job.claimant = nextClaimant\n    return job.claimEpoch\n"),
    ("hand off without holder check",
     'transitionProblem(job, "handOff") or holderProblem(job, claimant, epoch)', 'transitionProblem(job, "handOff")'),
    ("hand off from open or finished", "handOff = { from = { claimed = true, active = true } }",
     "handOff = { from = { open = true, claimed = true, active = true, finished = true } }"),
    ("hand off to the current holder", "    if nextClaimant == job.claimant then\n", "    if false then\n"),
    ("hand off to a non-text claimant", "    if not isText(nextClaimant) then\n", "    if false then\n"),
    ("hand off resets an active job", '    return issueEpoch(job, nextClaimant, "handoff")\n',
     '    job.state = JobLifecycle.CLAIMED\n    return issueEpoch(job, nextClaimant, "handoff")\n'),
    ("custody may pass the quantity", "if record.loaded + record.delivered > record.quantity then",
     "if record.loaded + record.delivered > record.quantity * 2 then"),
    ("custody may not reach the quantity", "if record.loaded + record.delivered > record.quantity then",
     "if record.loaded + record.delivered >= record.quantity then"),
    ("negative custody accepted", "record.loaded < 0 or not isFinite(record.delivered) or record.delivered < 0 then",
     "record.loaded < -1 or not isFinite(record.delivered) or record.delivered < -1 then"),
    ("loaded cargo without carrier", "(record.loaded > 0 and not isText(record.carrier)) or ", "false or "),
    ("carrier without loaded cargo", " or (record.loaded == 0 and record.carrier ~= nil) then", " then"),
    ("custody epoch above the claim", "record.custodyEpoch > record.claimEpoch then",
     "record.custodyEpoch > record.claimEpoch + 1 then"),
    ("cargo away from the source unrecorded", "    if record.custodyEpoch == 0 and (record.loaded > 0",
     "    if false and (record.loaded > 0"),
    ("custody written by a stale holder",
     'transitionProblem(job, "recordCustody") or holderProblem(job, claimant, epoch)',
     'transitionProblem(job, "recordCustody")'),
    ("custody written on an open job", "recordCustody = { from = { claimed = true, active = true } }",
     "recordCustody = { from = { open = true, claimed = true, active = true } }"),
    ("delivery taken back", "    if seen.delivered < job.delivered then\n", "    if false then\n"),
    ("custody stamp not raised", "seen.loaded, seen.delivered, seen.carrier, job.claimEpoch",
     "seen.loaded, seen.delivered, seen.carrier, job.custodyEpoch"),
    ("custody current under any claim", "current = held and job.custodyEpoch == job.claimEpoch", "current = held"),
    ("cargo at the source miscounted", "atSource = job.quantity - (job.loaded + job.delivered)",
     "atSource = job.quantity - job.loaded"),
    ("custody subtracted in two steps", "atSource = job.quantity - (job.loaded + job.delivered)",
     "atSource = job.quantity - job.loaded - job.delivered"),
    ("observation metatable unchecked", "    if getmetatable(observation) ~= nil then\n", "    if false then\n"),
    ("protected observation read", "if getmetatable(observation) ~= nil then", "if getmetatable(observation) then"),
    ("refused observation restamps custody", "    if getmetatable(observation) ~= nil then\n",
     "    if getmetatable(observation) ~= nil then\n        job.custodyEpoch = job.claimEpoch\n"),
    ("custody stamp not saved", '"loaded", "delivered", "carrier", "custodyEpoch" }', '"loaded", "delivered", "carrier" }'),
    ("in-memory custody unchecked", "stateProblem(job) or custodyProblem(job)", "stateProblem(job)"),
    ("custody observation not checked", "    if type(observation) ~= \"table\" then\n", "    if false then\n"),
    ("refused hand off writes the job",
     "    if problem ~= nil then\n        return nil, problem\n    end\n    if nextClaimant == job.claimant then\n",
     "    if problem ~= nil then\n"
     '        if type(job) == "table" and (job.state == "open" or job.state == "finished") then\n'
     '            job.releaseReason = "cancel"\n        end\n'
     "        return nil, problem\n    end\n    if nextClaimant == job.claimant then\n"),
)

LIFECYCLE_LUA54_MUTANTS = (
    ("integer arithmetic", "return value * 1.0", "return value"),
    ("integer quantity", "asFloat(spec.quantity)", "spec.quantity"),
    ("integer custody quantity", "asFloat(job.quantity)", "job.quantity"),
    ("integer claim stamp", "local claimEpoch = asFloat(job.claimEpoch)", "local claimEpoch = job.claimEpoch"),
    ("integer custody stamp", "asFloat(job.custodyEpoch)", "job.custodyEpoch"),
    ("integer loaded", "asFloat(amounts.loaded)", "amounts.loaded"),
    ("integer delivered", "asFloat(amounts.delivered)", "amounts.delivered"),
    ("integer caller epoch", "    epoch = asFloat(epoch)\n", ""),
    ("integer counter", "    job.claimEpoch = asFloat(job.claimEpoch)\n", ""),
    ("integer record", "asFloat(job[name])", "job[name]"),
)

# The spec case each mutant must fail, by mutant name.
LIFECYCLE_CASES = {
    "integer arithmetic": "recordCustody refuses two maximum integers without changing the job",
    "integer quantity": "JobLifecycle integer limits match float inputs",
    "integer custody quantity": "custody reads caller amounts and stamps as floats",
    "integer claim stamp": "custody reads caller amounts and stamps as floats",
    "integer custody stamp": "custody reads caller amounts and stamps as floats",
    "integer loaded": "custody reads caller amounts and stamps as floats",
    "integer delivered": "custody reads caller amounts and stamps as floats",
    "integer caller epoch": "whole epochs stay exact as floats through the last claim",
    "integer counter": "whole epochs stay exact as floats through the last claim",
    "integer record": "JobLifecycle integer limits match float inputs",
    "stale epoch accepted": "fresh handback: the old holder's epoch is stale after a new claim, so nothing resumes",
    "start skips custody": "start requires fresh custody after cancel and reclaim",
    "start refuses current custody": "start accepts current custody after a claimed job changes hands",
    "start checks custody before epoch": "start checks state, claimant and epoch before custody",
    "second claim allowed": "claim race: a second claimant is denied and the first keeps the job",
    "claim keeps the epoch": "claim binds one claimant and returns epoch one",
    "cancel keeps the claimant": "cancel returns a claimed job to the board and records why",
    "finish from claimed": "finish needs an active job",
    "zero quantity accepted": "new refuses zero, negative, NaN, infinite and text quantities",
    "open record with claimant loads": "fromRecord refuses records that break the lifecycle",
    "held record without claimant loads": "fromRecord refuses records that break the lifecycle",
    "open record released without a claim loads": "fromRecord refuses records that break the lifecycle",
    "shallow job check": "a table with a job's id, state and epoch but not its other fields is refused, not moved",
    "non-job argument indexed": "no function raises when handed nil instead of a job",
    "non-job argument indexed by a holder transition": "no function raises when handed nil instead of a job",
    "non-job argument copied by toRecord": "no function raises when handed nil instead of a job",
    "exhausted epoch reissued": "a claim at MAX_EPOCH is refused and changes nothing",
    "loaded epoch above the bound accepted": "fromRecord refuses records that break the lifecycle",
    "unknown release reason loads": "fromRecord refuses records that break the lifecycle",
    "table with a metatable read": "a table with a metatable or a value that raises when shown is refused, not raised",
    "state shown through its metamethod":
        "a table with a metatable or a value that raises when shown is refused, not raised",
    "claimant shown through its metamethod":
        "a table with a metatable or a value that raises when shown is refused, not raised",
    "epoch shown through its metamethod":
        "a table with a metatable or a value that raises when shown is refused, not raised",
    "hand off keeps the old epoch": "hand off passes a claimed job to the next claimant with a new epoch",
    "hand off without holder check": "hand off refuses a caller without the current claim and changes nothing",
    "hand off from open or finished": "hand off is refused on open and finished jobs",
    "refused hand off writes the job": "hand off is refused on open and finished jobs",
    "hand off to the current holder":
        "hand off refuses an empty, missing or non-text next claimant, and the current holder",
    "hand off to a non-text claimant":
        "hand off refuses an empty, missing or non-text next claimant, and the current holder",
    "hand off resets an active job":
        "hand off keeps an active job active, with its identity, route, cargo and quantity",
    "custody may pass the quantity": "loaded plus delivered may reach the quantity exactly but not pass it",
    "custody may not reach the quantity": "loaded plus delivered may reach the quantity exactly but not pass it",
    "negative custody accepted": "recordCustody refuses observations it cannot hold and changes nothing",
    "loaded cargo without carrier": "recordCustody refuses observations it cannot hold and changes nothing",
    "carrier without loaded cargo": "recordCustody refuses observations it cannot hold and changes nothing",
    "custody epoch above the claim": "fromRecord refuses custody that recordCustody cannot produce",
    "cargo away from the source unrecorded": "fromRecord refuses custody that recordCustody cannot produce",
    "custody written by a stale holder":
        "fresh handback after a takeover returns the job with its custody and the next claim starts from it (153)",
    "custody written on an open job": "recordCustody refuses an open and a finished job",
    "delivery taken back": "a delivery is never taken back; the same amount again is accepted",
    "custody stamp not raised": "the holder records custody and sees it as current",
    "custody current under any claim": "a handoff keeps the custody but the next holder does not see it as current",
    "cargo at the source miscounted": "loaded plus delivered may reach the quantity exactly but not pass it",
    "custody subtracted in two steps": "atSource subtracts the sum of loaded and delivered",
    "observation metatable unchecked": "recordCustody refuses a raising observation without changing custody",
    "protected observation read": "every lifecycle function refuses metatables on each table argument",
    "refused observation restamps custody": "recordCustody refuses a raising observation without changing custody",
    "custody stamp not saved": "custody survives toRecord and fromRecord and the holder carries on",
    "in-memory custody unchecked": "a job whose custody was broken in memory is refused by every call",
    "custody observation not checked": "recordCustody refuses observations it cannot hold and changes nothing",
}


class JobLifecycleSpecTest(lua_spec.Lua54SpecCase):
    """The lifecycle spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "job_lifecycle_spec.lua"
    MODULES = (MODULE,)
    MUTATED = MODULE
    MUTANTS = LIFECYCLE_MUTANTS
    LUA54_MUTANTS = LIFECYCLE_LUA54_MUTANTS
    MUTANT_CASES = LIFECYCLE_CASES


if __name__ == "__main__":
    unittest.main()

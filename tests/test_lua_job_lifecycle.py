# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua job lifecycle spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

MODULE = lua_spec.ROOT / "lua" / "fae" / "JobLifecycle.lua"

# Each mutant plants one defect the spec must catch: (name, original text, replacement).
LIFECYCLE_MUTANTS = (
    ("stale epoch accepted", "    if epoch ~= job.claimEpoch then", "    if false then"),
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
    ("shallow job check", "local problem = fieldProblem(job) or stateProblem(job)\n",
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
)


class JobLifecycleSpecTest(lua_spec.LuaSpecCase):
    """The lifecycle spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "job_lifecycle_spec.lua"
    MODULES = (MODULE,)
    MUTATED = MODULE
    MUTANTS = LIFECYCLE_MUTANTS


if __name__ == "__main__":
    unittest.main()

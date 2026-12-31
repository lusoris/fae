# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua authority spec under each installed runtime, Lua 5.4 included; prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

CLOCKS = lua_spec.ROOT / "lua" / "bullshift" / "Clocks.lua"
AUTHORITY = lua_spec.ROOT / "lua" / "bullshift" / "Authority.lua"

# Each mutant plants one defect in Authority.lua the spec must catch: (name, original text, replacement).
AUTHORITY_MUTANTS = (
    (
        "second owner while the lease runs",
        "    if current ~= nil then\n",
        "    if false then\n",
    ),
    (
        "grant keeps the old epoch",
        "registry.chains[chain] = { epoch = epoch, holder = holder,",
        "registry.chains[chain] = { epoch = state.epoch, holder = holder,",
    ),
    (
        "revoke keeps the epoch",
        "    registry.chains[chain] = { epoch = epoch }\n",
        "    registry.chains[chain] = { epoch = state.epoch }\n",
    ),
    (
        "revoke keeps the holder",
        "    registry.chains[chain] = { epoch = epoch }\n",
        (
            "    registry.chains[chain] = { epoch = epoch, holder = state.holder, deadline = state.deadline,"
            " sequence = state.sequence }\n"
        ),
    ),
    (
        "stale epoch accepted",
        "    if command.epoch ~= state.epoch then\n",
        "    if false then\n",
    ),
    (
        "another holder accepted",
        "    if command.holder ~= holder then\n",
        "    if false then\n",
    ),
    (
        "lease from an earlier segment kept",
        "Clocks.leaseExpired(state.deadline, now) ~= false then",
        "Clocks.leaseExpired(state.deadline, now) == true then",
    ),
    (
        "ended lease ignored",
        "    if state.holder == nil or Clocks.leaseExpired(state.deadline, now) ~= false then\n",
        "    if state.holder == nil then\n",
    ),
    (
        "command deadline ignored",
        "    if Clocks.leaseExpired(command.deadline, now) ~= false then\n",
        "    if false then\n",
    ),
    (
        "replayed sequence accepted",
        "    if command.sequence <= state.sequence then\n",
        "    if command.sequence < state.sequence then\n",
    ),
    (
        "conflicting payload not told apart",
        "if command.sequence == state.sequence and command.operation ~= state.operation then",
        "if false then",
    ),
    (
        "any accepted command acts",
        "    if command.sequence ~= state.sequence or command.operation ~= state.operation then\n",
        "    if false then\n",
    ),
    (
        "deadline before now accepted",
        '    if ended then\n        return nil, "deadline must lie after now"',
        '    if false then\n        return nil, "deadline must lie after now"',
    ),
    (
        "epochs wrap at the bound",
        "    if state.epoch >= Authority.MAX_EPOCH then",
        "    if state.epoch > Authority.MAX_EPOCH then",
    ),
    (
        "grant at MAX_EPOCH allowed",
        '        return nil, "epochs of chain " .. chain .. " are used up; a grant would reuse an old epoch"',
        "        return Authority.MAX_EPOCH",
    ),
    (
        "revoke at the bound keeps the holder",
        "    local epoch = state.epoch < Authority.MAX_EPOCH and state.epoch + 1 or Authority.MAX_EPOCH\n",
        (
            "    if state.epoch >= Authority.MAX_EPOCH then return Authority.MAX_EPOCH end\n"
            "    local epoch = state.epoch + 1\n"
        ),
    ),
    (
        "revoke at the bound returns nil",
        "    local epoch = state.epoch < Authority.MAX_EPOCH and state.epoch + 1 or Authority.MAX_EPOCH\n",
        (
            "    if state.epoch >= Authority.MAX_EPOCH then\n"
            "        registry.chains[chain] = { epoch = Authority.MAX_EPOCH }\n"
            '        return nil, "epochs used up"\n'
            "    end\n"
            "    local epoch = state.epoch + 1\n"
        ),
    ),
    (
        "load keeps the saved epoch",
        "        registry.chains[record.chain] = { epoch = epoch }\n",
        "        registry.chains[record.chain] = { epoch = saved }\n",
    ),
    (
        "chain saved twice accepted",
        "    if chains[record.chain] ~= nil then\n",
        "    if false then\n",
    ),
    (
        "holder saved",
        "records[#records + 1] = { chain = chain, epoch = state.epoch }",
        "records[#records + 1] = { chain = chain, epoch = state.epoch, holder = state.holder }",
    ),
    (
        "load at the epoch bound",
        "    if not isCount(record.epoch, Authority.MAX_EPOCH) then",
        "    if not isCount(record.epoch, math.huge) then",
    ),
    (
        "fromRecords refuses MAX_EPOCH",
        "    if not isCount(record.epoch, Authority.MAX_EPOCH) then",
        "    if not isCount(record.epoch, Authority.MAX_EPOCH - 1) then",
    ),
    (
        "fromRecords loads MAX_EPOCH as MAX_EPOCH + 1",
        "        local epoch = saved < Authority.MAX_EPOCH and saved + 1 or Authority.MAX_EPOCH\n",
        "        local epoch = saved + 1\n",
    ),
    (
        "zero accepted as epoch or sequence",
        "value >= 1 and value <= max",
        "value >= 0 and value <= max",
    ),
    (
        "game clock deadline accepted",
        'if type(stamp) ~= "table" or stamp.domain ~= Clocks.MONOTONIC then',
        'if type(stamp) ~= "table" then',
    ),
    (
        "grant keeps the caller's deadline table",
        "deadline = copyStamp(deadline), sequence = 0 }",
        "deadline = deadline, sequence = 0 }",
    ),
    (
        "accept keeps the caller's deadline table",
        "    state.accepted = copyStamp(command.deadline)\n",
        "    state.accepted = command.deadline\n",
    ),
    (
        "actuate ignores the accepted deadline",
        "    if not sameStamp(command.deadline, state.accepted) then\n",
        "    if false then\n",
    ),
    (
        "deadline compare ignores the seconds",
        "kept ~= nil and stamp.segment + 0.0 == kept.segment and stamp.seconds + 0.0 == kept.seconds",
        "kept ~= nil and stamp.segment + 0.0 == kept.segment",
    ),
    (
        "stamp metatable read",
        "metatableProblem(stamp, what)",
        "nil",
    ),
    (
        "registry metatable accepted",
        'metatableProblem(registry, "registry")',
        "nil",
    ),
    (
        "command metatable read",
        'metatableProblem(command, "command")',
        "nil",
    ),
    (
        "saved record metatable read",
        'metatableProblem(record, "record " .. index)',
        "nil",
    ),
    (
        "saved list metatable read",
        'metatableProblem(records, "records")',
        "nil",
    ),
    (
        "damaged saved list accepted",
        'listLength(records, "records")',
        "#records",
    ),
    (
        "gap in the saved list accepted",
        "        if list[index] == nil then\n",
        "        if false then\n",
    ),
    (
        "next holder keeps the old sequence",
        "deadline = copyStamp(deadline), sequence = 0 }",
        "deadline = copyStamp(deadline), sequence = state.sequence or 0 }",
    ),
    (
        "refused grant raises the epoch",
        "    if current ~= nil then\n",
        "    if current ~= nil then\n        state.epoch = state.epoch + 1\n",
    ),
    (
        "refused sequence replaces the accepted operation",
        "    if command.sequence <= state.sequence then\n",
        "    if command.sequence <= state.sequence then\n        state.operation = command.operation\n",
    ),
    (
        "large epoch or sequence formatted in scientific notation",
        '    return string.format("%.0f", value)\n',
        "    return tostring(value)\n",
    ),
    (
        "command epoch above the bound accepted",
        "    if not isCount(command.epoch, Authority.MAX_EPOCH) then\n",
        "    if not isCount(command.epoch, math.huge) then\n",
    ),
    (
        "command sequence above the bound accepted",
        "    if not isCount(command.sequence, Authority.MAX_SEQUENCE) then\n",
        "    if not isCount(command.sequence, math.huge) then\n",
    ),
    (
        "command epoch reason omits the upper bound",
        '        return "command epoch must be a whole number from 1 to " .. wholeText(Authority.MAX_EPOCH)\n',
        '        return "command epoch must be a whole number from 1"\n',
    ),
    (
        "command sequence reason omits the upper bound",
        '        return "command sequence must be a whole number from 1 to " .. wholeText(Authority.MAX_SEQUENCE)\n',
        '        return "command sequence must be a whole number from 1"\n',
    ),
    (
        "record epoch reason omits the upper bound",
        (
            '        return "record " .. index .. ": epoch must be a whole number from 1 to "'
            " .. wholeText(Authority.MAX_EPOCH)\n"
        ),
        '        return "record " .. index .. ": epoch must be a whole number from 1"\n',
    ),
)

# Defects only a runtime with an integer subtype shows, so only Lua 5.4 can fail on them.
AUTHORITY_LUA54_MUTANTS = (
    (
        "accepted deadline kept as an integer",
        "seconds = stamp.seconds + 0.0 }",
        "seconds = stamp.seconds }",
    ),
    (
        "loaded epoch kept as a float",
        "        local saved = math.floor(record.epoch)\n",
        "        local saved = record.epoch\n",
    ),
)

# The spec case each planted defect must fail.
AUTHORITY_CASES = {
    "second owner while the lease runs":
        "grant refuses a second owner while the lease runs, the same holder included (VS08)",
    "grant keeps the old epoch":
        "a lease ends exactly at its deadline and the chain goes to the next holder at the next epoch",
    "revoke keeps the epoch": "revoke ends the holder's authority at once and the old token cannot write (VS06)",
    "revoke keeps the holder": "revoke ends the holder's authority at once and the old token cannot write (VS06)",
    "stale epoch accepted": "revoke ends the holder's authority at once and the old token cannot write (VS06)",
    "another holder accepted": "accept refuses a writer that does not hold the chain (VS08)",
    "lease from an earlier segment kept":
        "a lease from before a monotonic restart is not restored: the chain is free in the new segment",
    "ended lease ignored":
        "a lease ends exactly at its deadline and the chain goes to the next holder at the next epoch",
    "command deadline ignored": "accept and actuate refuse a command at or past its own deadline",
    "replayed sequence accepted": "accept refuses a replay and an older sequence",
    "conflicting payload not told apart":
        "accept refuses the last sequence with another operation as a conflicting payload",
    "any accepted command acts": "actuate passes for the last accepted command only",
    "deadline before now accepted":
        "grant refuses a deadline not after now, off the monotonic clock or from another segment",
    "epochs wrap at the bound":
        "grant refuses at MAX_EPOCH while revoke still clears the holder at MAX_EPOCH",
    "grant at MAX_EPOCH allowed":
        "grant refuses at MAX_EPOCH while revoke still clears the holder at MAX_EPOCH",
    "revoke at the bound keeps the holder":
        "grant refuses at MAX_EPOCH while revoke still clears the holder at MAX_EPOCH",
    "revoke at the bound returns nil":
        "grant refuses at MAX_EPOCH while revoke still clears the holder at MAX_EPOCH",
    "load keeps the saved epoch":
        "fromRecords restores no holder and raises each epoch, so a command from before the save is stale",
    "chain saved twice accepted":
        "fromRecords refuses malformed, duplicate and out-of-range records and keeps MAX_EPOCH stable",
    "holder saved": "toRecords saves only epochs, sorted by chain",
    "load at the epoch bound":
        "fromRecords refuses malformed, duplicate and out-of-range records and keeps MAX_EPOCH stable",
    "fromRecords refuses MAX_EPOCH":
        "every list made by toRecords is accepted by fromRecords, MAX_EPOCH chains included",
    "fromRecords loads MAX_EPOCH as MAX_EPOCH + 1":
        "fromRecords refuses malformed, duplicate and out-of-range records and keeps MAX_EPOCH stable",
    "zero accepted as epoch or sequence": "accept and actuate refuse a malformed command, now or registry",
    "game clock deadline accepted":
        "grant refuses a deadline not after now, off the monotonic clock or from another segment",
    "grant keeps the caller's deadline table":
        "a caller changing its deadline table after grant does not move the lease",
    "accept keeps the caller's deadline table":
        "actuate needs the accepted deadline; another one takes a higher sequence through accept",
    "actuate ignores the accepted deadline":
        "actuate needs the accepted deadline; another one takes a higher sequence through accept",
    "deadline compare ignores the seconds":
        "actuate needs the accepted deadline; another one takes a higher sequence through accept",
    "stamp metatable read": "every authority function refuses metatables on each table argument",
    "registry metatable accepted": "every authority function refuses metatables on each table argument",
    "command metatable read": "every authority function refuses metatables on each table argument",
    "saved record metatable read": "a nested deadline, chain or record with a metatable is refused without reading it",
    "saved list metatable read": "a saved list with a metatable is refused, never loaded as an empty registry",
    "damaged saved list accepted": "fromRecords refuses a damaged list instead of dropping its chains",
    "gap in the saved list accepted": "fromRecords refuses a damaged list instead of dropping its chains",
    "next holder keeps the old sequence": "a new grant starts its sequences again at 1",
    "refused grant raises the epoch":
        "a refused grant or accept changes nothing: the holder and its last command go on",
    "refused sequence replaces the accepted operation":
        "a refused grant or accept changes nothing: the holder and its last command go on",
    "large epoch or sequence formatted in scientific notation":
        "refusal reasons print large epochs and sequences as whole numbers",
    "command epoch above the bound accepted": "accept and actuate refuse a malformed command, now or registry",
    "command sequence above the bound accepted": "accept and actuate refuse a malformed command, now or registry",
    "command epoch reason omits the upper bound": "accept and actuate refuse a malformed command, now or registry",
    "command sequence reason omits the upper bound": "accept and actuate refuse a malformed command, now or registry",
    "record epoch reason omits the upper bound":
        "fromRecords refuses malformed, duplicate and out-of-range records and keeps MAX_EPOCH stable",
    "accepted deadline kept as an integer": "actuate takes the accepted deadline as an integer or a float",
    "loaded epoch kept as a float": "a saved epoch given as a float is stored and printed as a whole number",
}


class AuthoritySpecTest(lua_spec.Lua54SpecCase):
    """The authority spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "authority_spec.lua"
    MODULES = (CLOCKS, AUTHORITY)
    MUTATED = AUTHORITY
    MUTANTS = AUTHORITY_MUTANTS
    LUA54_MUTANTS = AUTHORITY_LUA54_MUTANTS
    MUTANT_CASES = AUTHORITY_CASES


if __name__ == "__main__":
    unittest.main()

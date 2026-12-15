# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the Lua job board spec under each installed Lua 5.1 runtime, and prove it fails on planted defects."""

from __future__ import annotations

import unittest

import lua_spec

LIFECYCLE = lua_spec.ROOT / "lua" / "fae" / "JobLifecycle.lua"
BOARD = lua_spec.ROOT / "lua" / "fae" / "JobBoard.lua"

# Each mutant plants one defect in JobBoard.lua the spec must catch: (name, original text, replacement).
BOARD_MUTANTS = (
    ("duplicate id accepted", 'if board.byId[job.id] ~= nil then\n        return nil, "job "',
     'if false then\n        return nil, "job "'),
    ("cap off by one", "#board.order >= JobBoard.MAX_JOBS", "#board.order > JobBoard.MAX_JOBS"),
    ("unknown id not named", "local job = board.byId[id]\n    if job == nil then",
     "local job = board.byId[id]\n    if false then"),
    ("list ignores the state", "if state == nil or job.state == state then", "if true then"),
    ("releaseClaimant releases another claimant's job", "if HELD[job.state] and job.claimant == claimant then",
     "if HELD[job.state] then"),
    ("releaseClaimant skips the rehearsal", "local refused = handBackProblem(job, claimant)", "local refused = nil"),
    ("releaseClaimant skips active jobs",
     "local HELD = { [JobLifecycle.CLAIMED] = true, [JobLifecycle.ACTIVE] = true }",
     "local HELD = { [JobLifecycle.CLAIMED] = true }"),
    ("removeFinished drops an active job", "if job.state == JobLifecycle.FINISHED then",
     "if job.state ~= JobLifecycle.OPEN then"),
    ("toRecords hands out the live jobs", "records[index] = JobLifecycle.toRecord(job)", "records[index] = job"),
    ("fromRecords cap off by one", "if count > JobBoard.MAX_JOBS then", "if count > JobBoard.MAX_JOBS + 1 then"),
    ("fromRecords key check dropped", "if key < 1 or math.floor(key) ~= key then", "if false then"),
    ("fromRecords accepts a duplicate id", 'if board.byId[job.id] ~= nil then\n            return nil, "record "',
     'if false then\n            return nil, "record "'),
    ("forged board accepted", 'if type(board) ~= "table" or rawget(board, BOARD) ~= true then',
     'if type(board) ~= "table" then'),
    ("board marker read through __index", "rawget(board, BOARD) ~= true", "board[BOARD] ~= true"),
    ("id shown through its metamethod", 'if type(id) ~= "string" then', "if false then"),
    ("state shown through its metamethod", 'if state ~= nil and type(state) ~= "string" then', "if false then"),
    ("records with a metatable read", "    if getmetatable(records) ~= nil then\n", "    if false then\n"),
    ("record key shown through its metamethod", 'if type(key) ~= "number" then\n            return nil, "records',
     'if false then\n            return nil, "records'),
)


class JobBoardSpecTest(lua_spec.LuaSpecCase):
    """The board spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "job_board_spec.lua"
    MODULES = (LIFECYCLE, BOARD)
    MUTATED = BOARD
    MUTANTS = BOARD_MUTANTS


if __name__ == "__main__":
    unittest.main()

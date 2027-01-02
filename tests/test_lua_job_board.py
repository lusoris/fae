# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the job board spec and its planted defects on Lua 5.1 runtimes and Lua 5.4 when installed."""

from __future__ import annotations

import unittest

import lua_spec

LIFECYCLE = lua_spec.ROOT / "lua" / "bullshift" / "JobLifecycle.lua"
BOARD = lua_spec.ROOT / "lua" / "bullshift" / "JobBoard.lua"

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
    ("removeFinished drops an active job",
     "if job.state == JobLifecycle.FINISHED then\n            retired[#retired + 1]",
     "if job.state ~= JobLifecycle.OPEN then\n            retired[#retired + 1]"),
    ("toRecords hands out the live jobs", "        records[index] = record\n", "        records[index] = job\n"),
    ("fromRecords cap off by one", "if count > limit then", "if count > limit + 1 then"),
    ("fromRecords key check dropped", "if key < 1 or math.floor(key) ~= key then", "if false then"),
    ("fromRecords accepts a duplicate id", 'if board.byId[job.id] ~= nil then\n            return nil, "record "',
     'if false then\n            return nil, "record "'),
    ("forged board accepted", 'if type(board) ~= "table" or rawget(board, BOARD) ~= true then',
     'if type(board) ~= "table" then'),
    ("board marker read through __index", "rawget(board, BOARD) ~= true", "board[BOARD] ~= true"),
    ("list skips board validation", "function JobBoard.list(board, state)\n    local problem = boardProblem(board)",
     "function JobBoard.list(board, state)\n    local problem = nil"),
    ("protected board accepted", "if getmetatable(board) ~= nil then", "if getmetatable(board) then"),
    ("id shown through its metamethod", 'if type(id) ~= "string" then', "if false then"),
    ("state shown through its metamethod", 'if state ~= nil and type(state) ~= "string" then', "if false then"),
    ("records with a metatable read", "    if getmetatable(array) ~= nil then\n", "    if false then\n"),
    ("removed id added again", "if wasRemoved(board, job.id) then", "if false then"),
    ("removeFinished forgets the id", "        gone[id] = true\n", ""),
    ("removeFinished does not save the id", "            retired[#retired + 1] = job.id\n", ""),
    ("retired cap off by one", "#ids > JobBoard.MAX_RETIRED", "#ids > JobBoard.MAX_RETIRED + 1"),
    ("retired cap counted before compaction", "#ids > JobBoard.MAX_RETIRED", "#retired > JobBoard.MAX_RETIRED"),
    ("lower numbers added again", "return number <= highest", "return board.retired[id] == true"),
    ("highest removed number added again", "return number <= highest", "return number < highest"),
    ("next number refused", "return number <= highest", "return number <= highest + 1"),
    ("numbered ids not compacted", "if id == top or numberOf(id) == nil then", "if true then"),
    ("last number taken as highest", "if number ~= nil and number > highest then", "if number ~= nil then"),
    ("leading zero read as a number", '"^job%-([1-9]%d*)$"', '"^job%-(%d+)$"'),
    ("number limit not applied", "(#digits == #MAX_DIGITS and digits > MAX_DIGITS)", "false"),
    ("toRecords hands out the live retired ids", "    return records, retired\n",
     "    return records, board.retiredIds\n"),
    ("fromRecords drops the retired ids", "    board.retired, board.retiredIds = set, ids\n", ""),
    ("fromRecords accepts a retired record id", "if set[job.id] then", "if false then"),
    ("retired id repeat accepted", "if set[id] then", "if false then"),
    ("retired id type unchecked", 'if type(id) ~= "string" or id == "" then', "if false then"),
    ("record key shown through its metamethod", 'if type(key) ~= "number" then\n            return nil, what',
     'if false then\n            return nil, what'),
    ("toRecords saves a hole", "        if record == nil then\n            return nil, \"job \" .. index",
     "        if false then\n            return nil, \"job \" .. index"),
    ("board hand off runs hand back", 'JobBoard.handOff = holderCall("handOff")', 'JobBoard.handOff = holderCall("handBack")'),
    ("board custody record runs the custody read", 'JobBoard.recordCustody = holderCall("recordCustody")',
     'JobBoard.recordCustody = holderCall("custody")'),
    ("board custody read runs the record", 'JobBoard.custody = holderCall("custody")',
     'JobBoard.custody = holderCall("recordCustody")'),
)

# Board.add and Board.fromRecords delegate numeric input to the lifecycle.
BOARD_LUA54_MUTANTS = (
    ("integer added quantity", "asFloat(spec.quantity)", "spec.quantity"),
    ("integer restored fields", "asFloat(job[name])", "job[name]"),
)

# The spec case each mutant must fail, by mutant name.
BOARD_CASES = {
    "integer added quantity": "JobBoard integer limits match float inputs",
    "integer restored fields": "JobBoard integer limits match float inputs",
    "duplicate id accepted": "add refuses an id already on the board and keeps the first job",
    "cap off by one": "add accepts MAX_JOBS jobs and refuses one more",
    "unknown id not named": "get returns the job by id and refuses an unknown id by name",
    "list ignores the state": "list filters by state and keeps board order",
    "releaseClaimant releases another claimant's job":
        "releaseClaimant hands back only the claimed and active jobs of that claimant",
    "releaseClaimant skips the rehearsal": "a refused releaseClaimant hands back none of the claimant's jobs",
    "releaseClaimant skips active jobs": "releaseClaimant hands back only the claimed and active jobs of that claimant",
    "removeFinished drops an active job": "removeFinished drops finished jobs and keeps the others in order",
    "toRecords hands out the live jobs": "toRecords returns copies and fromRecords keeps none of the records",
    "toRecords saves a hole": "toRecords refuses a job changed by hand and names its place instead of saving a hole",
    "fromRecords cap off by one":
        "fromRecords accepts MAX_JOBS records and an empty array, and refuses one record more",
    "fromRecords key check dropped": "fromRecords refuses a non-table and a table that is not an array 1..n",
    "fromRecords accepts a duplicate id": "fromRecords names the index of a refused record and the id it repeats",
    "forged board accepted": "no function raises when handed something that is not a board",
    "board marker read through __index":
        "no function raises on a table with a metatable or a value whose metamethods raise",
    "list skips board validation": "every board function refuses metatables on each table argument",
    "protected board accepted": "every board function refuses metatables on each table argument",
    "id shown through its metamethod":
        "no function raises on a table with a metatable or a value whose metamethods raise",
    "state shown through its metamethod":
        "no function raises on a table with a metatable or a value whose metamethods raise",
    "records with a metatable read":
        "no function raises on a table with a metatable or a value whose metamethods raise",
    "removed id added again": "a removed id is never added again, so its old claim token cannot act on a later job",
    "removeFinished forgets the id": "removeFinished keeps one numbered id, the highest, and every other id",
    "removeFinished does not save the id": "toRecords saves the retired ids and fromRecords keeps refusing them",
    "retired cap off by one": "the retired ids stop at MAX_RETIRED: fromRecords and removeFinished refuse one more",
    "toRecords hands out the live retired ids": "toRecords saves the retired ids and fromRecords keeps refusing them",
    "fromRecords drops the retired ids": "toRecords saves the retired ids and fromRecords keeps refusing them",
    "fromRecords accepts a retired record id":
        "fromRecords refuses a malformed retired field and a record whose id is retired",
    "retired id repeat accepted": "fromRecords refuses a malformed retired field and a record whose id is retired",
    "retired id type unchecked": "fromRecords refuses a malformed retired field and a record whose id is retired",
    "record key shown through its metamethod":
        "no function raises on a table with a metatable or a value whose metamethods raise",
    "retired cap counted before compaction": "the refusal of removeFinished counts the retired ids after compaction",
    "lower numbers added again": "a removed number also retires every lower number that is not on the board",
    "highest removed number added again": "a removed number also retires every lower number that is not on the board",
    "next number refused": "a removed number also retires every lower number that is not on the board",
    "numbered ids not compacted": "removeFinished keeps one numbered id, the highest, and every other id",
    "last number taken as highest": "fromRecords accepts several numbered retired ids and add uses the highest",
    "leading zero read as a number": "an id that is not a numbered id retires only itself",
    "number limit not applied": "an id that is not a numbered id retires only itself",
    "board hand off runs hand back":
        "hand off runs through the board: the next claimant holds the job with a new epoch",
    "board custody record runs the custody read":
        "custody runs through the board: the holder records it and a cancel keeps it on the board",
    "board custody read runs the record":
        "custody runs through the board: the holder records it and a cancel keeps it on the board",
}


class JobBoardSpecTest(lua_spec.Lua54SpecCase):
    """The board spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "job_board_spec.lua"
    MODULES = (LIFECYCLE, BOARD)
    MUTATED = BOARD
    MUTANTS = BOARD_MUTANTS
    LUA54_MUTATED = LIFECYCLE
    LUA54_MUTANTS = BOARD_LUA54_MUTANTS
    MUTANT_CASES = BOARD_CASES


if __name__ == "__main__":
    unittest.main()

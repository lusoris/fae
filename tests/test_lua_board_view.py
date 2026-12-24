# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the board view spec and its planted defects on the installed Lua 5.1 runtimes."""

from __future__ import annotations

import unittest

import lua_spec

LIFECYCLE = lua_spec.ROOT / "lua" / "fae" / "JobLifecycle.lua"
BOARD = lua_spec.ROOT / "lua" / "fae" / "JobBoard.lua"
VIEW = lua_spec.ROOT / "lua" / "fae" / "BoardView.lua"

# Each mutant plants one defect in BoardView.lua the spec must catch: (name, original text, replacement).
VIEW_MUTANTS = (
    ("selection not clamped at the end", "    if selected > count then\n        return count\n",
     "    if selected > count then\n        return selected\n"),
    ("finished job stepped", "if job.state == JobLifecycle.FINISHED then", "if false then"),
    ("epoch ignored", "return JobBoard.start(view.board, job.id, view.claimant, job.claimEpoch)",
     "return JobBoard.start(view.board, job.id, view.claimant, 1)"),
    ("open job released", "if job.state ~= JobLifecycle.CLAIMED and job.state ~= JobLifecycle.ACTIVE then",
     "if false then"),
    ("decimal comma refused", 'string.gsub(text, ",", ".")', "text"),
    ("zero quantity accepted", "number <= 0 or number == math.huge", "number < 0 or number == math.huge"),
    ("blank accepted", 'or string.match(text, "^%s*$") then', "then"),
    ("retired ids not counted", "        used[#used + 1] = id\n", ""),
    ("window too long", "BoardView.MAX_LINES = 12", "BoardView.MAX_LINES = 13"),
    ("window not centred", "view.selected - math.floor(BoardView.MAX_LINES / 2)", "view.selected"),
    ("source and destination swapped", "job.quantity, job.source, job.destination,",
     "job.quantity, job.destination, job.source,"),
    ("refused form kept", "    view.form = nil\n    local full", "    local full"),
    ("full board starts the form", "viewProblem(view) or roomProblem(view.board)", "viewProblem(view)"),
    ("full board refused in words", "    if full ~= nil then\n", "    if false then\n"),
    ("full bound off by one", "if #jobs >= JobBoard.MAX_JOBS then", "if #jobs > JobBoard.MAX_JOBS then"),
    ("cleared limit refused in words", "if pastClearLimit(view.board) then", "if false then"),
    ("cleared limit off by one", "> JobBoard.MAX_RETIRED", ">= JobBoard.MAX_RETIRED"),
)

# The spec case each mutant must fail, by mutant name.
VIEW_CASES = {
    "selection not clamped at the end": "the selection stays inside the job count",
    "finished job stepped": "act takes a job one step per call and refuses a finished one",
    "epoch ignored": "act uses the current claim epoch of a job claimed before",
    "open job released": "release hands back a claimed or active job and refuses the rest",
    "decimal comma refused": "the add form asks four fields in order and adds the job",
    "zero quantity accepted": "a bad quantity or a blank text is refused and the field asked again",
    "blank accepted": "a bad quantity or a blank text is refused and the field asked again",
    "retired ids not counted": "a new job id is one above the highest of jobs and retired ids",
    "window too long": "lines show a title, at most twelve jobs around the selection and a hint",
    "window not centred": "lines show a title, at most twelve jobs around the selection and a hint",
    "source and destination swapped": "a job line shows cargo, quantity, places, state and claimant",
    "refused form kept": "a refusal of the board ends the form",
    "full board starts the form": "a full board is refused before the first field is asked",
    "full board refused in words": "a refusal of the board ends the form",
    "full bound off by one": "a full board is refused before the first field is asked",
    "cleared limit refused in words": "clear refuses with a key only past the limit of cleared jobs",
    "cleared limit off by one": "clear refuses with a key only past the limit of cleared jobs",
}


class BoardViewSpecTest(lua_spec.LuaSpecCase):
    """The view spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "board_view_spec.lua"
    MODULES = (LIFECYCLE, BOARD, VIEW)
    MUTATED = VIEW
    MUTANTS = VIEW_MUTANTS
    MUTANT_CASES = VIEW_CASES


if __name__ == "__main__":
    unittest.main()

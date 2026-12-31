# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the board view spec and its planted defects on the installed Lua 5.1 runtimes."""

from __future__ import annotations

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
LIFECYCLE = SOURCE / "JobLifecycle.lua"
BOARD = SOURCE / "JobBoard.lua"
SHARED = SOURCE / "SharedBoard.lua"
VIEW = SOURCE / "BoardView.lua"
AMBIGUOUS = '"^0*[1-9]%d*%.%d%d%d$"'

# Each mutant plants one defect in BoardView.lua the spec must catch: (name, original text, replacement).
VIEW_MUTANTS = (
    ("selection not clamped at the end", "    if selected > count then\n        return count\n",
     "    if selected > count then\n        return selected\n"),
    ("finished job stepped", "if job.state == JobLifecycle.FINISHED then", "if false then"),
    ("epoch ignored", "SharedBoard.request(job, action)",
     'SharedBoard.request({id = job.id, state = job.state, '
     'claimEpoch = action == "start" and 1 or job.claimEpoch}, action)'),
    ("show loses selection", "if selected and job.id == selected.id then", "if false then"),
    ("client mutates board", "if view.send then return view.send(request) end",
     "if view.send then SharedBoard.apply(view.shared, view.claimant, request) return view.send(request) end"),
    ("open job released", "if job.state ~= JobLifecycle.CLAIMED and job.state ~= JobLifecycle.ACTIVE then",
     "if false then"),
    ("decimal comma refused", 'string.gsub(text, ",", ".")', "text"),
    ("thousands group accepted",
     f'    if string.match(plain, {AMBIGUOUS}) then\n        return nil\n    end\n', ""),
    ("leading zero three decimals refused", AMBIGUOUS, '"^%d+%.%d%d%d$"'),
    ("three-digit thousands group accepted", AMBIGUOUS, '"^0*[1-9]%d?%.%d%d%d$"'),
    ("four-digit thousands group accepted", AMBIGUOUS, '"^0*[1-9]%d?%d?%.%d%d%d$"'),
    ("zero-padded thousands group accepted", AMBIGUOUS, '"^[1-9]%d*%.%d%d%d$"'),
    ("two decimals refused", AMBIGUOUS, '"^0*[1-9]%d*%.%d%d$"'),
    ("four decimals refused", AMBIGUOUS, '"^0*[1-9]%d*%.%d%d%d"'),
    ("zero quantity accepted", "number <= 0 or number == math.huge", "number < 0 or number == math.huge"),
    ("blank accepted", 'or string.match(text, "^%s*$") then', "then"),
    ("window too long", "BoardView.MAX_LINES = 12", "BoardView.MAX_LINES = 13"),
    ("window not centred", "view.selected - math.floor(BoardView.MAX_LINES / 2)", "view.selected"),
    ("source and destination swapped", "row.quantity, row.source, row.destination,",
     "row.quantity, row.destination, row.source,"),
    ("rows cut at MAX_LINES", "for index, job in ipairs(jobs) do -- bound: MAX_JOBS jobs",
     "for index = 1, math.min(#jobs, BoardView.MAX_LINES) do local job = jobs[index]"),
    ("row source and destination swapped", "source = job.source,\n        destination = job.destination,",
     "source = job.destination,\n        destination = job.source,"),
    ("select accepts zero", "if index < 1 or index > #jobs then", "if index < 0 or index > #jobs then"),
    ("select off by one at end", "if index < 1 or index > #jobs then", "if index < 1 or index > #jobs + 1 then"),
    ("select accepts fraction", 'if type(index) ~= "number" or index ~= index or index % 1 ~= 0 then',
     'if type(index) ~= "number" or index ~= index then'),
    ("select accepts empty board", '    if #jobs == 0 then\n        return nil, "bullshift_reason_no_job"\n    end\n', ""),
    ("nextStep misses open job", '[JobLifecycle.OPEN] = "bullshift_button_claim",', ""),
    ("refused form kept", "        view.form = nil\n        if not request", "        if not request"),
    ("full board starts the form", "if #jobs >= JobBoard.MAX_JOBS then", "if false then"),
    ("full bound off by one", "if #jobs >= JobBoard.MAX_JOBS then", "if #jobs > JobBoard.MAX_JOBS then"),
    ("refusal of clear replaced", "if not ok then return nil, refused end\n    if view.send",
     'if not ok then return nil, "bullshift_reason_view" end\n    if view.send'),
    ("singular used for 0", '#jobs == 1 and "bullshift_job"', '#jobs <= 1 and "bullshift_job"'),
    ("plural used for 1", '#jobs == 1 and "bullshift_job"', 'false and "bullshift_job"'),
    ("helper claimant untranslated", 'elseif string.sub(claimant, 1, #HELPER) == HELPER then', "elseif false then"),
    ("helper matched past prefix", "string.sub(claimant, 1, #HELPER) == HELPER",
     "string.find(claimant, HELPER, 1, true) ~= nil"),
    ("client labels the host as you", "job.claimant == view.claimant and not view.send",
     "job.claimant == view.claimant"),
)

# The spec case each mutant must fail, by mutant name.
VIEW_CASES = {
    "client labels the host as you": "host claim and own claim in a client view",
    "selection not clamped at the end": "the selection stays inside the job count",
    "finished job stepped": "act takes a job one step per call and refuses a finished one",
    "epoch ignored": "act uses the current claim epoch of a job claimed before",
    "open job released": "release hands back a claimed or active job and refuses the rest",
    "decimal comma refused": "the add form asks four fields in order and adds the job",
    "thousands group accepted": "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "leading zero three decimals refused": "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "three-digit thousands group accepted":
        "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "four-digit thousands group accepted":
        "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "zero-padded thousands group accepted":
        "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "two decimals refused": "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "four decimals refused": "ambiguous three-decimal groups are refused while unambiguous decimals pass",
    "zero quantity accepted": "a bad quantity or a blank text is refused and the field asked again",
    "blank accepted": "a bad quantity or a blank text is refused and the field asked again",
    "show loses selection": "show follows the selected id then clamps without losing the form",
    "client mutates board": "client actions send one request each and leave the mirror unchanged",
    "window too long": "lines show a title, at most twelve jobs around the selection and a hint",
    "window not centred": "lines show a title, at most twelve jobs around the selection and a hint",
    "source and destination swapped": "a job line shows cargo, quantity, places, state and claimant",
    "rows cut at MAX_LINES": "rows return all jobs in board order with six string fields",
    "row source and destination swapped": "rows return all jobs in board order with six string fields",
    "select accepts zero": "select sets the selection inside the job count and refuses values outside",
    "select off by one at end": "select sets the selection inside the job count and refuses values outside",
    "select accepts fraction": "select sets the selection inside the job count and refuses values outside",
    "select accepts empty board": "select sets the selection inside the job count and refuses values outside",
    "nextStep misses open job": "nextStep names the next transition or falls back to next step",
    "refused form kept": "a refusal of the board ends the form",
    "full board starts the form": "a full board is refused before the first field is asked",
    "full bound off by one": "a full board is refused before the first field is asked",
    "refusal of clear replaced": "clear passes a refusal of the board on as its own text",
    "singular used for 0": "title uses singular for one job and plural for zero and two",
    "plural used for 1": "title uses singular for one job and plural for zero and two",
    "helper claimant untranslated": "board row and text line translate a helper claimant prefix only",
    "helper matched past prefix": "board row and text line translate a helper claimant prefix only",
}


class BoardViewSpecTest(lua_spec.LuaSpecCase):
    """The view spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "board_view_spec.lua"
    MODULES = (LIFECYCLE, BOARD, SOURCE / "Receipts.lua", SOURCE / "BoardSave.lua", SHARED, VIEW)
    MUTATED = VIEW
    MUTANTS = VIEW_MUTANTS
    MUTANT_CASES = VIEW_CASES


class SharedAddSpecTest(lua_spec.LuaSpecCase):
    """Keep the view's numbering and full-board mutants at the server decision point."""

    SPEC = BoardViewSpecTest.SPEC
    MODULES = BoardViewSpecTest.MODULES
    MUTATED = SHARED
    MUTANTS = (
        ("retired ids not counted", "Board.numberOf(id) or 0", "0"),
        ("id above the limit counted", "Board.numberOf(record.id)",
         'tonumber(string.match(record.id, "^job%-(%d+)$"))'),
        ("largest number refused early", "highest >= Board.MAX_NUMBER", "highest >= Board.MAX_NUMBER - 1"),
        ("full board refused in words", "if #records >= Board.MAX_JOBS then", "if false then"),
    )
    MUTANT_CASES = {
        "retired ids not counted": "a new job id is one above the highest of jobs and retired ids",
        "id above the limit counted": "an id above the largest number does not count for the next job id",
        "largest number refused early": "the largest number is the last job id",
        "full board refused in words": "a refusal of the board ends the form",
    }


if __name__ == "__main__":
    unittest.main()

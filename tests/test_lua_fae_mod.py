# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the mod shell spec and its planted defects on the installed Lua 5.1 runtimes."""

from __future__ import annotations

import unittest

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "fae"
LIFECYCLE = SOURCE / "JobLifecycle.lua"
BOARD = SOURCE / "JobBoard.lua"
SAVE = SOURCE / "BoardSave.lua"
VIEW = SOURCE / "BoardView.lua"
MOD = SOURCE / "FaeMod.lua"

# Each mutant plants one defect in FaeMod.lua the spec must catch: (name, original text, replacement).
MOD_MUTANTS = (
    ("document not released", "    delete(id)\n", ""),
    ("refused load starts empty", 'leave without saving to keep it")\n        return\n',
     'leave without saving to keep it")\n        ready(JobBoard.new(), true, false)\n        return\n'),
    ("refused load gives no hint", '"copy the file before the game saves, then leave without saving to keep it"',
     '""'),
    ("key flags changed", "callback, false, true, false, true)", "callback, false, true, true, true)"),
    ("refused key unreported", "if registered == false then", "if false then"),
    ("unknown result reported as refusal", "if registered == false then", "if registered ~= true then"),
    ("refused key reported every time", "        Mod.reported[seen] = true\n", ""),
    ("own context opened", "    for _, action in ipairs(ACTIONS) do -- bound: seven actions\n",
     "    binding:beginActionEventsModification(nil)\n"
     "    for _, action in ipairs(ACTIONS) do -- bound: seven actions\n"),
    ("registration context closed", '    for _, action in ipairs(ACTIONS) do -- bound: seven actions\n',
     '    binding:endActionEventsModification()\n'
     '    for _, action in ipairs(ACTIONS) do -- bound: seven actions\n'),
    ("events outlive the game's removal", "registerActionEvent(name, component,", "registerActionEvent(name, Mod,"),
    ("absent input binding raises", "    if binding == nil then\n", "    if false then\n"),
    ("absent registration call unguarded",
     'if not present(binding.registerActionEvent, "g_inputBinding.registerActionEvent", what) then', "if false then"),
    ("unread board overwritten", "if state.unread and fileExists(path) then", "if false then"),
    ("hooks installed twice", "    if Mod.installed then\n        return\n    end\n", ""),
    ("keys act on a closed board", 'if view == nil or (name ~= "FAE_BOARD_TOGGLE" and not view.open) then',
     "if view == nil then"),
    ("refusal not shown", "    BoardView.say(view, reason)\nend", "end"),
    ("state kept after deleteMap", "function Mod.deleteMap()\n    Mod.state = nil\n",
     "function Mod.deleteMap()\n"),
    ("failed save ignored", "if not saveXMLFile(id) then", "saveXMLFile(id)\n        if false then"),
    ("missing name printed each time", "        Mod.reported[name] = true\n", ""),
    ("cancel ignored", "    if not clickOk then\n", "    if false then\n"),
    ("closed board drawn", "    if not state.view.open then\n        return\n    end\n", ""),
    ("draw errors reach the game", "    guarded(DRAWING, draw)\n", "    draw()\n"),
    ("new savegame reported as missing name", "if info ~= nil and info.savegameDirectory == nil then",
     "if false then"),
)

# The spec case each mutant must fail, by mutant name.
MOD_CASES = {
    "document not released": "a job added by hand survives save and load",
    "refused load starts empty": "a refused load keeps the board closed and saving off",
    "refused load gives no hint": "a refused load keeps the board closed and saving off",
    "key flags changed": "every key triggers on key down only and starts active",
    "refused key unreported": "a key the game refuses prints one line per action however often it registers",
    "unknown result reported as refusal": "an unknown or successful registration result prints no key line",
    "refused key reported every time": "a key the game refuses prints one line per action however often it registers",
    "own context opened": "key events go into the context the game has open",
    "registration context closed": "a caller with another open context and an argument gets the events there",
    "events outlive the game's removal": "the game's removal takes the key events, so none doubles",
    "absent input binding raises": "each missing name prints one line and never raises",
    "absent registration call unguarded": "each missing name prints one line and never raises",
    "unread board overwritten": "a savegame without a directory never overwrites an unread board",
    "hooks installed twice": "hooks are installed once when the file is loaded twice",
    "keys act on a closed board": "the board is drawn only while open and other keys wait for it",
    "refusal not shown": "a refusal shows on the board's message line until the next success",
    "state kept after deleteMap": "deleteMap drops the state",
    "failed save ignored": "a failed write prints the reason and releases the document",
    "missing name printed each time": "each missing name prints one line and never raises",
    "cancel ignored": "a refused quantity is asked again and a cancelled dialog ends the form",
    "closed board drawn": "the board is drawn only while open and other keys wait for it",
    "draw errors reach the game": "an error inside the game's calls never reaches the game",
    "new savegame reported as missing name": "a new savegame without a folder starts empty and reports no missing name",
}


class FaeModSpecTest(lua_spec.LuaSpecCase):
    """The shell spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "fae_mod_spec.lua"
    MODULES = (LIFECYCLE, BOARD, SAVE, VIEW, MOD)
    MUTATED = MOD
    MUTANTS = MOD_MUTANTS
    MUTANT_CASES = MOD_CASES


if __name__ == "__main__":
    unittest.main()

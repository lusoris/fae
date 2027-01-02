# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Require real board races and mirror replays to catch each named shared-board defect."""

import lua_spec

SOURCE = lua_spec.ROOT / "lua" / "bullshift"
SHARED = SOURCE / "SharedBoard.lua"

# Defect, unique source text, replacement, case that must fail.
DEFECTS = (
    ("refresh ignores loaded", " or old.loaded ~= job.loaded", "",
     "refresh publishes loaded litres"),
    ("refresh ignores delivered", " or old.delivered ~= job.delivered", "",
     "refresh publishes delivered litres"),
    ("refresh ignores carrier", " or old.carrier ~= job.carrier", "",
     "refresh publishes the carrier"),
    ("refresh ignores epoch", " or old.claimEpoch ~= job.claimEpoch", "",
     "refresh remembers ordered job fields and touches once per changed board"),
    ("refresh ignores order", "old.id ~= job.id or ", "",
     "refresh remembers ordered job fields and touches once per changed board"),
    ("claimant from request", "Board.claim(board, id, claimant)", "Board.claim(board, id, request[2])",
     "VS08 first of two claimants wins in either order"),
    ("state ignored", "job.state ~= request[3] or ", "",
     "same epoch with a stale state cannot finish"),
    ("epoch ignored", " or job.claimEpoch ~= epoch", "",
     "handback makes an open job stale even in the same state"),
    ("holder ignored", "if held and job.claimant ~= claimant", "if false",
     "foreign holder takes precedence even with the current epoch"),
    ("confirmation removed", "if custody.observedEpoch > 0 and not custody.current then", "if false then",
     "start keeps counted cargo across claims and reload until unload finishes"),
    ("unobserved custody confirmed", "custody.observedEpoch > 0 and ", "",
     "start leaves unrecorded custody at epoch zero"),
    ("current custody confirmed", " and not custody.current", "",
     "start skips recording current custody"),
    ("amounts cleared", "Board.recordCustody(board, id, claimant, epoch, custody)",
     "Board.recordCustody(board, id, claimant, epoch, { loaded = 0, delivered = 0 })",
     "start keeps counted cargo across claims and reload until unload finishes"),
    ("active custody confirmed", 'action == "start" and job.state == Lifecycle.CLAIMED', 'action == "start"',
     "start on an active handoff cannot change custody"),
    ("confirmation refusal ignored", "if not ok then return nil, problem end", "",
     "refused starts leave old custody and revision untouched"),
    ("revision on refusal", "if not result then return nil, reason", "if not result then SharedBoard.touch(shared) "
     "return nil, reason", "VS08 first of two claimants wins in either order"),
    ("no revision on success", "SharedBoard.touch(shared)\n    return true", "return true",
     "VS08 first of two claimants wins in either order"),
    ("older accepted", "revision <= mirror.revision", "revision == mirror.revision",
     "a complete older revision arriving late cannot replace the mirror"),
    ("unfinished shown", "if pending.received < count then return false", "if pending.received < count then "
     "mirror.board = Board.new() return false",
     "a missing part keeps the last board until a newer revision completes"),
    ("checksum ignored", "if not board then return nil, ledgerOrReason end", "if not board then return Board.new() end",
     "checksum damage preserves the last board and a later state repairs it"),
    ("real ledger sent", 'xml, Receipts.new("bullshift")', 'xml, shared.ledger or Receipts.new("bullshift")',
     "delivered cargo travels without server receipts"),
    ("release all", "name:sub(1, #prefix) == prefix", "true",
     "reopen releases only the loaded player prefix"),
    ("named fields accepted", "for key, value in pairs(array) do", "for key, value in ipairs(array) do",
     "untrusted requests leave records and revision unchanged"),
    ("retired ids ignored", "Board.numberOf(id) or 0", "0",
     "server numbers concurrent adds and never reuses cleared ids"),
    ("part count ignored", "elseif pending.count ~= count then", "elseif false then",
     "malformed parts and contradictory counts do not corrupt pending state"),
    ("no part bound", "unsigned(part[3], MAX_PARTS)", "unsigned(part[3], 1000)",
     "malformed parts and contradictory counts do not corrupt pending state"),
    ("duplicates counted", "if pending.parts[index] then return false end", "",
     "a missing part keeps the last board until a newer revision completes"),
)


class SharedBoardSpecTest(lua_spec.LuaSpecCase):
    """Run on installed 5.1 runtimes and require the first runtime to reject every mutant."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "shared_board_spec.lua"
    MODULES = (SOURCE / "JobLifecycle.lua", SOURCE / "JobBoard.lua", SOURCE / "Receipts.lua",
               SOURCE / "BoardSave.lua", SHARED, SOURCE / "Haul.lua")
    MUTATED = SHARED
    MUTANTS = tuple((name, old, new) for name, old, new, _ in DEFECTS)  # bound: declared defects
    MUTANT_CASES = {name: case for name, _, _, case in DEFECTS}  # bound: declared defects

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Run the board save spec and its planted defects on the installed Lua 5.1 runtimes."""

from __future__ import annotations

import unittest

import lua_spec

LIFECYCLE = lua_spec.ROOT / "lua" / "bullshift" / "JobLifecycle.lua"
BOARD = lua_spec.ROOT / "lua" / "bullshift" / "JobBoard.lua"
RECEIPTS = lua_spec.ROOT / "lua" / "bullshift" / "Receipts.lua"
SAVE = lua_spec.ROOT / "lua" / "bullshift" / "BoardSave.lua"

# Each mutant plants one defect in BoardSave.lua the spec must catch: (name, original text, replacement).
SAVE_MUTANTS = (
    ("unknown root queried", "if root ~= BoardSave.ROOT and root ~= BoardSave.OLD_ROOT then", "if false then"),
    ("old version ignored", "local source = readDocument(xml, root)", "local source = readDocument(xml)"),
    ("old paths ignored", "local source, invalid = readDocument(xml, root)",
     "local source, invalid = readDocument(xml)"),
    ("old scope retained", 'receipts and receipts.scope == "fae"', "false"),
    ("scope change failure ignored", "if not migrated then return nil, reason end", ""),
    ("other scopes migrated", 'receipts and receipts.scope == "fae"', "receipts"),
    ("current scope silently repaired", "root == BoardSave.OLD_ROOT and receipts", "receipts"),
    ("old checksum ignored", "if mismatch ~= nil then", "if mismatch ~= nil and root ~= BoardSave.OLD_ROOT then"),
    ("old retired ids lost", "local id = xml.getString(retiredPath(index))",
     "local id = xml.root ~= BoardSave.OLD_ROOT and xml.getString(retiredPath(index)) or nil"),
    ("checksum without receipts", "        sum = addRecords(sum, receipts.entries, RECEIPT)\n", ""),
    ("checksum without scope", "        sum = addToSum(sum, receipts.scope)\n", ""),
    ("version 1 refused", "if version ~= 1 and version ~= BoardSave.FORMAT_VERSION then",
     "if version ~= BoardSave.FORMAT_VERSION then"),
    ("legacy treated as foreign", "return version ~= nil and version ~= 1 and", "return version ~= nil and"),
    ("receipt limit raised", "local MAX_RECEIPTS = 10000", "local MAX_RECEIPTS = 10001"),
    ("write limit skipped", "if #receipts.entries > MAX_RECEIPTS then", "if false then"),
    ("receipt field dropped", " or unknownFieldProblem(receipts.entries, RECEIPT)", ""),
    ("receipt comparison skipped", "return compareRecords(receipts.entries, saved.entries, RECEIPT)", "return true"),
    ("receipt replay skipped", "Receipts.fromRecords(records, records.scope)", "Receipts.new(records.scope)"),
    ("version check dropped", "if version ~= 1 and version ~= BoardSave.FORMAT_VERSION then", "if false then"),
    ("missing version counted as another format", "return version ~= nil and version ~=", "return version ~="),
    ("other format not told",
     "return version ~= nil and version ~= 1 and version ~= BoardSave.FORMAT_VERSION", "return false"),
    ("version written first",
     "    xml.setInt(JOB_COUNT_PATH, #records)\n",
     "    xml.setInt(VERSION_PATH, BoardSave.FORMAT_VERSION)\n    xml.setInt(JOB_COUNT_PATH, #records)\n"),
    ("job cap off by one", "readCount(xml, JOB_COUNT_PATH, JobBoard.MAX_JOBS)",
     "readCount(xml, JOB_COUNT_PATH, JobBoard.MAX_JOBS + 1)"),
    ("retired ids not written", "        xml.setString(retiredPath(index), id)\n", ""),
    ("precision weakened", 'string.format("%.17g", value)', 'string.format("%.6g", value)'),
    ("missing version accepted", 'return "the save has no format version"', "return nil"),
    ("negative count accepted", "if count < 0 then", "if false then"),
    ("refused toRecords ignored", "    if records == nil then\n        return nil, retired\n",
     "    if records == nil then\n        records, retired = {}, {}\n    end\n    if false then\n"),
    ("fractional count accepted", "if count ~= count or count % 1 ~= 0 then", "if false then"),
    ("infinite number accepted",
     "if number == nil or number ~= number or number == math.huge or number == -math.huge then",
     "if number == nil then"),
    ("missing retired id accepted", "if id == nil then", "if false then"),
    ("unknown field dropped", "if not row.known[name] then", "if false then"),
    ("job number not compared", "if #wanted ~= #others then", "if false then"),
    ("job fields not compared", "if record[field[1]] ~= other[field[1]] then", "if false then"),
    ("retired number not compared", "if #wantedRetired ~= #otherRetired then", "if false then"),
    ("retired ids not compared", "if otherRetired[index] ~= id then", "if false then"),
    ("checksum not compared", "if stored ~= checksum(records, retired, receipts) then", "if false then"),
    ("missing checksum accepted", 'return "the save has no checksum"', "return nil"),
    ("checksum problem always nil", "local mismatch, stored = checksumProblem(xml, board, receipts)",
     "local mismatch, stored = nil, 0"),
    ("field left out of the sum", "sum = addToSum(sum, storedText(field[2], record[field[1]]))",
     'sum = field[1] == "carrier" and sum or addToSum(sum, storedText(field[2], record[field[1]]))'),
    ("length left out of the sum", 'piece = #text .. ":" .. text', "piece = text"),
    ("mark not written",
     "    if rejected ~= nil then\n        xml.setInt(REJECTED_PATH, rejected == 0 and 0 or rejected)\n    end\n", ""),
    ("mark not read", "local rejected = xml.getInt(REJECTED_PATH)", "local rejected = nil"),
    ("mark counted into the checksum",
     "xml.setInt(CHECKSUM_PATH, checksum(records, retired, receipts))",
     "xml.setInt(CHECKSUM_PATH, rejected and addToSum(checksum(records, retired, receipts), tostring(rejected))"
     " or checksum(records, retired, receipts))"),
    ("fractional mark accepted", " or rejected % 1 ~= 0", ""),
    ("negative mark accepted", " or rejected < 0", ""),
    ("oversized mark accepted", " or rejected >= CHECKSUM_MODULUS", ""),
    ("write mark not validated", "\n        or rejectedProblem(rejected)", ""),
    ("read mark not validated", "local badRejected = rejectedProblem(rejected)", "local badRejected = nil"),
)

# The spec case each mutant must fail, by mutant name.
SAVE_CASES = {
    "unknown root queried": "read accepts only the two board roots and defaults to BullShift",
    "old version ignored": "read accepts only the two board roots and defaults to BullShift",
    "old paths ignored": "read accepts only the two board roots and defaults to BullShift",
    "old scope retained": "old scope upgrades only after validating the original board and receipts",
    "scope change failure ignored": "a failed scope change refuses the whole import",
    "other scopes migrated": "old scope upgrades only after validating the original board and receipts",
    "current scope silently repaired": "old scope upgrades only after validating the original board and receipts",
    "old checksum ignored": "old scope upgrades only after validating the original board and receipts",
    "old retired ids lost": "old scope upgrades only after validating the original board and receipts",
    "checksum without receipts": "checksum covers a changed receipt digit, scope and count",
    "checksum without scope": "checksum covers a changed receipt digit, scope and count",
    "version 1 refused": "version 1 checks its original checksum and supplies an empty ledger",
    "legacy treated as foreign": "version 1 checks its original checksum and supplies an empty ledger",
    "receipt limit raised": "read bounds the receipt count and requires the scope",
    "write limit skipped": "write refuses an oversized receipt list before touching the document",
    "receipt field dropped": "write requires a ledger and refuses unknown receipt fields before writing",
    "receipt comparison skipped": "matches compares receipt scope, count and fields",
    "receipt replay skipped": "read refuses the entire board on damaged receipt evidence",
    "version check dropped": "read checks the version first and names the found and the supported version",
    "missing version counted as another format": "otherFormat tells another version from a damaged save",
    "other format not told": "otherFormat tells another version from a damaged save",
    "version written first": "write puts the format version last",
    "job cap off by one": "read refuses a bad job count",
    "retired ids not written": "a job in every state and the retired ids survive the round trip",
    "precision weakened": "custody amounts and numbers keep every digit",
    "missing version accepted": "read refuses a save without a format version",
    "negative count accepted": "read refuses a bad job count",
    "refused toRecords ignored": "write writes nothing when toRecords refuses",
    "fractional count accepted": "read refuses a bad job count",
    "infinite number accepted": "read refuses a number text that is no finite number and names job and field",
    "missing retired id accepted": "read refuses a missing retired id",
    "unknown field dropped": "write refuses a record field the format does not store",
    "job number not compared": "matches refuses a missing or an extra job",
    "job fields not compared": "matches names the first job field that differs",
    "retired number not compared": "matches refuses a missing, an extra or a changed retired id",
    "retired ids not compared": "matches refuses a missing, an extra or a changed retired id",
    "checksum not compared": "read refuses another checksum",
    "missing checksum accepted": "read refuses a save without a checksum",
    "checksum problem always nil":
        "a write that stopped early over an old document reads as the old board, the new one or not at all",
    "field left out of the sum": "read refuses a saved board with a changed or a dropped value",
    "length left out of the sum": "read refuses a character moved between neighbouring fields",
    "mark not written": "a rejected mark round trips outside the checksum",
    "mark not read": "a rejected mark round trips outside the checksum",
    "mark counted into the checksum": "a rejected mark round trips outside the checksum",
    "fractional mark accepted": "write and read refuse a rejected mark that is no checksum whole number",
    "negative mark accepted": "write and read refuse a rejected mark that is no checksum whole number",
    "oversized mark accepted": "write and read refuse a rejected mark that is no checksum whole number",
    "write mark not validated": "write and read refuse a rejected mark that is no checksum whole number",
    "read mark not validated": "write and read refuse a rejected mark that is no checksum whole number",
}


class BoardSaveSpecTest(lua_spec.LuaSpecCase):
    """The save spec passes on the module and fails on every planted defect."""

    SPEC = lua_spec.ROOT / "tests" / "lua" / "board_save_spec.lua"
    MODULES = (LIFECYCLE, BOARD, RECEIPTS, SAVE)
    MUTATED = SAVE
    MUTANTS = SAVE_MUTANTS
    MUTANT_CASES = SAVE_CASES


if __name__ == "__main__":
    unittest.main()

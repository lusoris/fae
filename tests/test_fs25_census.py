# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/fs25_census/census.py on a synthetic install tree.

The fixture is built in a temporary directory: no game files, no real
account data. It plants a fake account id, home path and licence key and
checks that none of them reach the census output.
"""

from __future__ import annotations

import io
import json
import pathlib
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tool_loader import load_tool

census = load_tool("tools/fs25_census/census.py")

FAKE_OWNER = "76500000000000042"
FAKE_HOME = "/home/fixture-user"
FAKE_KEY = "FIXTURE-KEY-0000-1111"

MANIFEST = f""""AppState"
{{
\t"appid"\t\t"2300320"
\t"name"\t\t"Farming Simulator 25"
\t"StateFlags"\t\t"4"
\t"installdir"\t\t"Farming Simulator 25"
\t"LastUpdated"\t\t"1794062370"
\t"SizeOnDisk"\t\t"123456"
\t"buildid"\t\t"111"
\t"LastOwner"\t\t"{FAKE_OWNER}"
\t"TargetBuildID"\t\t"111"
\t"InstalledDepots"
\t{{
\t\t"2300321"
\t\t{{
\t\t\t"manifest"\t\t"999"
\t\t\t"appid"\t\t"1"
\t\t}}
\t}}
}}
"""

SCRIPT_BINDING = """<?xml version="1.0" encoding="utf-8"?>
<scriptBinding>
  <function name="a" category="Physics"><input/><output/></function>
  <function name="b" category="Physics"><input/><output/></function>
  <function name="c" category="Sound"><input/><output/></function>
  <function name="d"><input/><output/></function>
</scriptBinding>
"""

SPECS = """﻿<?xml version="1.0" encoding="utf-8"?>
<specializations>
  <specialization name="trailer" className="Trailer" filename="x.lua"/>
  <specialization name="fillUnit" className="FillUnit" filename="y.lua"/>
</specializations>
"""

FILL_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<map><fillTypes>
  <fillType name="WHEAT"/><fillType name="BARLEY"/>
</fillTypes></map>
"""

LOG = f"""GIANTS Engine Runtime
  Mod Directory: {FAKE_HOME}/mods/
Farming Simulator 25 (Steam)
  Version: 1.14.0.1 b36556
  Language: en
  Time: 2025-11-01 15:28:33
  ModDesc Version: 104
  Mod Directory: {FAKE_HOME}/Documents/mods/
"""


def build_tree(base: pathlib.Path, version: str = "1.25.1.0", with_log: bool = True) -> tuple:
    """Write a synthetic library and profile; return their paths."""
    apps = base / "library" / "steamapps"
    game = apps / "common" / "Farming Simulator 25"
    (game / "sdk" / "debugger").mkdir(parents=True)
    (game / "sdk" / "xmlDoku").mkdir(parents=True)
    (game / "data" / "maps" / "mapEU").mkdir(parents=True)
    (game / "pdlc").mkdir()
    (apps / "compatdata" / "2300320").mkdir(parents=True)
    (apps / "appmanifest_2300320.acf").write_text(MANIFEST, encoding="utf-8")
    (apps / "compatdata" / "2300320" / "version").write_text("10.0-105\n", encoding="utf-8")
    (game / "VERSION").write_text(version, encoding="utf-8")
    (game / "FarmingSimulator2025.exe").write_bytes(b"")
    (game / "pdlc" / "fixturePack.dlc").write_bytes(b"")
    (game / "sdk" / "debugger" / "scriptBinding.xml").write_text(SCRIPT_BINDING, encoding="utf-8")
    (game / "sdk" / "xmlDoku" / "specializations.xml").write_text(SPECS, encoding="utf-8")
    (game / "data" / "maps" / "maps_fillTypes.xml").write_text(FILL_TYPES, encoding="utf-8")
    with zipfile.ZipFile(game / "sdk" / "debugger" / "gameSource.zip", "w") as archive:
        archive.writestr("dataS/scripts/ai/AISystem.lua", "-- fixture\n")
        archive.writestr("dataS/scripts/ai/jobs/Job.lua", "-- fixture\n")
        archive.writestr("dataS/scripts/Main.lua", "-- fixture\n")
        archive.writestr("dataS/scripts/readme.txt", "fixture\n")
    profile = base / "profile"
    (profile / "mods").mkdir(parents=True)
    (profile / "savegame1").mkdir()
    (profile / "extraContent.xml").write_text(f"<extraContent><key>{FAKE_KEY}</key></extraContent>", encoding="utf-8")
    if with_log:
        (profile / "log.txt").write_text(LOG, encoding="utf-8")
    return base / "library", profile


# Redacted Steam header from the 1.26.0.0 career in issue 237.
CURRENT_LOG = """Farming Simulator 25 (Steam)
  Game-Version: 1.26.0.0
  Build-Id: b42740
  Build-Revision: 84147
  Language: en
  Time: 2026-12-27 15:20:28
  ModDesc Version: 117
"""


class CensusLogVersions(unittest.TestCase):
    """Match only the installed game's version and its own descriptor."""

    def test_december_report_replays_from_its_dated_snapshot(self) -> None:
        """The dated report must survive a squash and later working census refreshes."""
        folder = pathlib.Path(__file__).resolve().parents[1] / "docs" / "p01"
        report = (folder / "fs25-census.md").read_text(encoding="utf-8")
        snapshot = folder / "fs25-census-2026-12-27.json"
        section = report.split("## Career check on 27 December 2026", 1)[1].split("\n## ", 1)[0]
        self.assertIn(f"[December census]({snapshot.name})", section)
        document = json.loads(snapshot.read_text(encoding="utf-8"))
        excerpt = section.split("```text\n", 1)[1].split("```", 1)[0]
        header = census.log_header(excerpt)
        self.assertEqual(header["game_version"], document["install"]["version_file"])
        self.assertEqual(document["profile"]["log"], {**header, "applies_to_installed_version": True})

    def inspect_log(self, text: str, installed: str = "1.26.0.0") -> dict:
        """Run the full census with the given game log and VERSION file."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp), version=installed)
            (profile / "log.txt").write_text(text, encoding="utf-8")
            return census.census(library, profile)

    def test_game_version_and_separate_build_id(self) -> None:
        """A current Steam header associates its descriptor with the install."""
        doc = self.inspect_log(CURRENT_LOG)
        log = doc["profile"]["log"]
        self.assertEqual((log["game_version"], log["game_build"], log["moddesc_version"]), ("1.26.0.0", "42740", 117))
        self.assertTrue(log["applies_to_installed_version"])
        self.assertFalse(any(g.startswith("moddesc_version") for g in doc["unknown"]))

    def test_explicit_version_never_inherits_a_legacy_build(self) -> None:
        """A generic version line cannot override a current game's own fields."""
        text = CURRENT_LOG.replace("  Build-Id: b42740", "  Version: 1.14.0.1 b36556")
        log = self.inspect_log(text)["profile"]["log"]
        self.assertEqual((log["game_version"], log["game_build"]), ("1.26.0.0", "unknown"))

    def test_mismatching_game_version_keeps_observed_descriptor_separate(self) -> None:
        """The observed version remains visible when the install has moved on."""
        doc = self.inspect_log(CURRENT_LOG, installed="1.26.0.1")
        self.assertFalse(doc["profile"]["log"]["applies_to_installed_version"])
        self.assertIn("moddesc_version for installed version 1.26.0.1 (last observed: 117 on 1.26.0.0)", doc["unknown"])

    def test_unrelated_or_incomplete_header_is_not_a_match(self) -> None:
        """Do not infer a match from another component, a partial version or two unknowns."""
        for text, installed in (
            (CURRENT_LOG.replace("Game-Version:", "Engine-Version:"), "1.26.0.0"),
            (CURRENT_LOG.replace("1.26.0.0", "1.26.0"), "1.26.0.0"),
            (CURRENT_LOG.replace("Farming Simulator 25", "Other"), "1.26.0.0"),
            (LOG.replace("Version: 1.14.0.1", "Plugin-Version: 1.14.0.1"), "1.14.0.1"),
            ("", ""),
        ):
            with self.subTest(text=text, installed=installed):
                doc = self.inspect_log(text, installed)
                self.assertFalse(doc["profile"]["log"]["applies_to_installed_version"])
                self.assertTrue(any(g.startswith("moddesc_version") for g in doc["unknown"]))

    def test_matching_version_alone_does_not_prove_a_descriptor(self) -> None:
        """A truncated log can identify the game but omit its descriptor."""
        doc = self.inspect_log(CURRENT_LOG.split("  ModDesc Version:")[0])
        self.assertTrue(doc["profile"]["log"]["applies_to_installed_version"])
        self.assertTrue(any(g.startswith("moddesc_version") for g in doc["unknown"]))

    def test_next_section_cannot_supply_or_replace_game_fields(self) -> None:
        """A component header ends the game block even within its length limit."""
        component = "Physics Runtime\n  Version: 1.26.0.0 b999\n  ModDesc Version: 999\n"
        for header in (LOG, CURRENT_LOG, "Farming Simulator 25 (Steam)\n"):
            with self.subTest(header=header):
                self.assertEqual(census.log_header(header + component), census.log_header(header))

    def test_blank_line_ends_the_header(self) -> None:
        """An empty section separator leaves the following version unassociated."""
        log = census.log_header("Farming Simulator 25 (Steam)\n\n  Game-Version: 1.26.0.0\n")
        self.assertNotIn("game_version", log)


class CensusPositive(unittest.TestCase):
    """The census reports the allow-listed facts of a complete tree."""

    def test_reads_manifest_install_sdk_and_profile(self) -> None:
        """Every allow-listed field of the fixture reaches the output."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp))
            doc = census.census(library, profile)
        self.assertEqual(doc["schema"], "fae.p01.census/1")
        self.assertEqual(doc["manifest"]["buildid"], "111")
        self.assertEqual(doc["manifest"]["size_on_disk_bytes"], 123456)
        self.assertEqual(doc["manifest"]["last_updated_utc"], "2026-11-07T14:39:30Z")
        self.assertEqual(doc["platform"]["proton_prefix_version"], "10.0-105")
        self.assertEqual(doc["install"]["version_file"], "1.25.1.0")
        self.assertEqual(doc["install"]["pdlc_count"], 1)
        self.assertEqual(doc["install"]["base_maps"], ["mapEU"])
        sdk = doc["install"]["sdk"]
        self.assertEqual(sdk["script_binding"]["functions"], 4)
        self.assertEqual(sdk["script_binding"]["by_category"], {"Physics": 2, "Sound": 1, "uncategorised": 1})
        self.assertEqual(sdk["game_source"]["lua_files"], 3)
        self.assertEqual(sdk["game_source"]["lua_files_by_script_dir"], {"ai": 2, "other": 1})
        self.assertEqual(sdk["specializations"]["names"], ["fillUnit", "trailer"])
        self.assertEqual(doc["install"]["fill_types"]["names"], ["BARLEY", "WHEAT"])
        log = doc["profile"]["log"]
        self.assertEqual((log["game_version"], log["game_build"], log["moddesc_version"]), ("1.14.0.1", "36556", 104))
        self.assertEqual(doc["profile"]["savegame_slots"], 1)

    def test_current_log_marks_moddesc_as_applicable(self) -> None:
        """A log from the installed version leaves no ModDesc gap."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp), version="1.14.0.1")
            doc = census.census(library, profile)
        self.assertTrue(doc["profile"]["log"]["applies_to_installed_version"])
        self.assertFalse(any(g.startswith("moddesc_version") for g in doc["unknown"]))


class CensusNegative(unittest.TestCase):
    """The census refuses bad input and never leaks redacted data."""

    def test_xml_readers_refuse_document_type_declarations(self) -> None:
        """Both XML readers refuse declarations before expanding internal entities."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "fixture.xml"
            path.write_text(
                '\ufeff\ufeff<?xml version="1.0"?>\n<!-- <!DOCTYPE root> -->\n<?sample instruction?>\n'
                '<!DOCTYPE root [<!ENTITY name "Fixture">]>'
                '<root><function category="&name;"/><tag name="&name;"/></root>',
                encoding="utf-8",
            )
            with mock.patch.object(census.ET, "fromstring", wraps=census.ET.fromstring) as parser:
                with self.assertRaises(census.CensusError) as binding_error:
                    census.script_binding(path)
                with self.assertRaises(census.CensusError) as named_error:
                    census.named_elements(path, "tag")
                self.assertEqual(parser.call_count, 0)
        self.assertEqual(str(binding_error.exception), "XML document type declarations are not supported")
        self.assertEqual(str(named_error.exception), "XML document type declarations are not supported")

    def test_xml_reader_refuses_utf16_autodetection(self) -> None:
        """NUL characters cannot make ElementTree reinterpret census text as UTF-16."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "fixture.xml"
            path.write_bytes('<root><tag name="sample"/></root>'.encode("utf-16le"))
            with self.assertRaises(census.CensusError) as error:
                census.named_elements(path, "tag")
        self.assertEqual(str(error.exception), "XML input contains a NUL character")

    def test_xml_readers_accept_declaration_text_in_a_comment(self) -> None:
        """Non-declaration text in comments and CDATA preserves ordinary entity parsing."""
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "fixture.xml"
            path.write_text(
                '<!-- <!DOCTYPE root> --><root><![CDATA[<!DOCTYPE root>]]>'
                '<function category="A&amp;B"/><tag name="A&amp;B"/></root>',
                encoding="utf-8",
            )
            self.assertEqual(census.script_binding(path)["by_category"], {"A&B": 1})
            self.assertEqual(census.named_elements(path, "tag"), ["A&B"])

    def test_output_holds_no_account_path_or_key(self) -> None:
        """Planted owner id, home path, licence key, DLC name and tmp path stay out."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp))
            text = json.dumps(census.census(library, profile))
        for secret in (FAKE_OWNER, FAKE_HOME, FAKE_KEY, "LastOwner", "fixturePack", tmp):
            self.assertNotIn(secret, text)

    def test_wrong_appid_is_refused(self) -> None:
        """A manifest for another app raises CensusError."""
        with self.assertRaises(census.CensusError):
            census.parse_manifest(MANIFEST.replace('"2300320"', '"1"', 1))

    def test_nested_appid_is_ignored(self) -> None:
        """Only depth-1 keys count: the depot table's appid is not read."""
        found = census.parse_manifest(MANIFEST)
        self.assertEqual(found["appid"], "2300320")
        self.assertNotIn("manifest", found)

    def test_missing_library_exits_2(self) -> None:
        """The CLI reports a missing manifest with exit code 2."""
        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            with redirect_stderr(err):
                code = census.main(["--library", tmp])
        self.assertEqual(code, 2)
        self.assertIn("appmanifest_2300320.acf", err.getvalue())


class CensusBoundary(unittest.TestCase):
    """Absent optional inputs become unknown, never zero."""

    def test_stale_log_names_moddesc_gap(self) -> None:
        """A log from an older version leaves the ModDesc version unknown."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp))
            doc = census.census(library, profile)
        self.assertFalse(doc["profile"]["log"]["applies_to_installed_version"])
        self.assertIn("moddesc_version for installed version 1.25.1.0 (last observed: 104 on 1.14.0.1)", doc["unknown"])

    def test_no_profile_and_no_log(self) -> None:
        """Without a profile or log the census still runs and names the gap."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp), with_log=False)
            no_profile = census.census(library, None)
            no_log = census.census(library, profile)
        self.assertEqual(no_profile["profile"], {"present": False})
        self.assertFalse(no_log["profile"]["log"]["game_header_found"])
        self.assertIn("unknown", no_profile["unknown"][0])

    def test_oversized_file_is_refused(self) -> None:
        """Files above the read cap raise CensusError instead of loading."""
        with tempfile.TemporaryDirectory() as tmp:
            big = pathlib.Path(tmp) / "big.txt"
            big.write_bytes(b"x" * (census.MAX_TEXT_BYTES + 1))
            with self.assertRaises(census.CensusError):
                census.read_text(big)

    def test_cli_writes_json(self) -> None:
        """The CLI prints parseable JSON on success."""
        with tempfile.TemporaryDirectory() as tmp:
            library, profile = build_tree(pathlib.Path(tmp))
            out = io.StringIO()
            with redirect_stdout(out):
                code = census.main(["--library", str(library), "--profile", str(profile)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["manifest"]["appid"], "2300320")


if __name__ == "__main__":
    unittest.main()

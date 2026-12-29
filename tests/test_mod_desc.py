# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check mod/modDesc.xml against the Lua files it loads and the icon it names."""

from __future__ import annotations

import pathlib
import re
import struct
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOD_DESC = ROOT / "mod" / "modDesc.xml"
SOURCE = ROOT / "lua" / "fae"
LANGUAGES = ("en", "de")


def parse() -> ET.Element:
    """Return the root element of modDesc.xml."""
    return ET.parse(MOD_DESC).getroot()


def source_files(root: ET.Element) -> list[str]:
    """Return the sourceFile paths in load order."""
    return [node.get("filename", "") for node in root.findall("extraSourceFiles/sourceFile")]


def code_of(path: pathlib.Path) -> str:
    """Return a Lua file without its line comments."""
    return re.sub(r"(?m)--.*$", "", path.read_text(encoding="utf-8"))


def l10n_names(root: ET.Element) -> list[str]:
    """Return all l10n text entry names in document order."""
    return [node.get("name", "") for node in root.findall("l10n/text")]


def l10n_texts(root: ET.Element) -> dict[str, ET.Element]:
    """Return the l10n text elements by name."""
    return {node.get("name", ""): node for node in root.findall("l10n/text")}


def check_l10n_entries(root: ET.Element, lua_keys: set[str]) -> list[str]:
    """Return faults for duplicate, empty or unused fae_ l10n entries in root."""
    faults: list[str] = []
    seen: set[str] = set()
    actions = {f"input_{node.get('name', '')}" for node in root.findall("actions/action")}
    for name in l10n_names(root):  # bound: l10n entries
        if name in seen:
            faults.append(f"duplicate l10n entry: {name}")
        seen.add(name)
        if name.startswith("fae_") and name not in lua_keys:
            faults.append(f"unused l10n entry: {name}")
        if name.startswith("input_") and name not in actions:
            faults.append(f"orphan action text: {name}")
    return faults


class ModDescTest(unittest.TestCase):
    """modDesc.xml is well formed and agrees with the Lua files."""

    def test_header(self) -> None:
        """The document parses and carries the release facts; multiplayer is off."""
        root = parse()
        self.assertEqual(root.tag, "modDesc")
        self.assertEqual(root.get("descVersion"), "104")
        self.assertEqual(root.findtext("author"), "Lusoris")
        self.assertEqual(root.findtext("version"), "0.1.0.0")
        self.assertEqual(root.findtext("iconFilename"), "icon_fae.dds")
        multiplayer = root.find("multiplayer")
        self.assertIsNotNone(multiplayer)
        self.assertEqual(multiplayer.get("supported"), "false")
        for tag in ("title", "description"):  # bound: two elements
            for language in LANGUAGES:  # bound: two languages
                self.assertTrue((root.findtext(f"{tag}/{language}") or "").strip(), f"{tag} {language}")

    def test_icon_is_a_512_pixel_dds(self) -> None:
        """The file iconFilename names lies in mod/, carries the DDS magic and is 512 by 512."""
        icon = MOD_DESC.parent / (parse().findtext("iconFilename") or "")
        self.assertTrue(icon.is_file(), str(icon))
        header = icon.read_bytes()[:20]
        self.assertEqual(header[:4], b"DDS ")
        self.assertEqual(struct.unpack_from("<II", header, 12), (512, 512))

    def test_every_source_file_exists_and_every_lua_file_is_listed(self) -> None:
        """The listed files are exactly the files of lua/fae, each once."""
        listed = source_files(parse())
        present = sorted(path.relative_to(ROOT).as_posix() for path in SOURCE.glob("*.lua"))
        self.assertEqual(sorted(listed), present)

    def test_load_order_puts_a_module_after_the_ones_it_needs(self) -> None:
        """A file that reads another module's global is listed after that module."""
        listed = source_files(parse())
        names = [pathlib.PurePosixPath(path).stem for path in listed]
        needs = 0
        for index, path in enumerate(listed):  # bound: listed files
            for name in set(re.findall(r"\bFae(\w+)", code_of(ROOT / path))):  # bound: globals named
                if name in names and name != names[index]:
                    needs += 1
                    self.assertLess(names.index(name), index, f"{path} needs {name}")
        self.assertGreater(needs, 0)

    def test_every_action_has_a_binding_and_a_text(self) -> None:
        """Each action the Lua registers is declared, bound on the keyboard and named."""
        root = parse()
        actions = [node.get("name", "") for node in root.findall("actions/action")]
        asked = set(re.findall(r'"(FAE_[A-Z_]+)"', code_of(SOURCE / "FaeMod.lua")))
        self.assertEqual(sorted(actions), sorted(asked))
        bindings = {
            node.get("action"): node.findall("binding[@device='KB_MOUSE_DEFAULT']")
            for node in root.findall("inputBinding/actionBinding")
        }
        texts = l10n_texts(root)
        for action in actions:  # bound: declared actions
            self.assertEqual(len(bindings.get(action, [])), 1, action)
            self.assertTrue(bindings[action][0].get("input"), action)
            self.assertIn(f"input_{action}", texts)
        for node in root.findall("actions/action"):  # bound: declared actions
            self.assertEqual(node.get("category"), "ONFOOT VEHICLE")

    def test_every_text_has_english_and_german(self) -> None:
        """No l10n entry lacks a language."""
        for name, node in l10n_texts(parse()).items():  # bound: l10n entries
            for language in LANGUAGES:  # bound: two languages
                self.assertTrue((node.findtext(language) or "").strip(), f"{name} {language}")

    def test_every_key_the_lua_asks_for_exists(self) -> None:
        """Each "fae_..." literal of the Lua files is an l10n entry, without duplicates or unused entries."""
        asked: set[str] = set()
        for path in SOURCE.glob("*.lua"):  # bound: Lua files
            asked.update(re.findall(r'"(fae_[a-z_]*[a-z])"', code_of(path)))
        self.assertIn("fae_title", asked)
        self.assertIn("fae_dialog_title", asked)
        self.assertIn("fae_job", asked)
        root = parse()
        texts = l10n_texts(root)
        self.assertEqual(sorted(asked - set(texts)), [])
        self.assertEqual(check_l10n_entries(root, asked), [])
        self.assertEqual(texts["fae_job"].findtext("en"), "job")
        self.assertEqual(texts["fae_job"].findtext("de"), "Auftrag")
        duplicate = ET.fromstring('<modDesc><l10n><text name="fae_a"/><text name="fae_a"/></l10n></modDesc>')
        self.assertIn("duplicate l10n entry: fae_a", check_l10n_entries(duplicate, {"fae_a"}))
        unused = ET.fromstring('<modDesc><l10n><text name="fae_unused"/></l10n></modDesc>')
        self.assertIn("unused l10n entry: fae_unused", check_l10n_entries(unused, set()))

    def test_board_dialog_loads_between_board_view_and_fae_mod(self) -> None:
        """BoardDialog.lua loads after BoardView.lua and before FaeMod.lua, and names no game globals."""
        listed = source_files(parse())
        self.assertLess(listed.index("lua/fae/BoardView.lua"), listed.index("lua/fae/BoardDialog.lua"))
        self.assertLess(listed.index("lua/fae/BoardDialog.lua"), listed.index("lua/fae/FaeMod.lua"))
        dialog_code = code_of(SOURCE / "BoardDialog.lua")
        for global_name in ("g_gui", "g_i18n", "g_currentModDirectory", "g_inputBinding"):  # bound: four globals
            self.assertIsNone(re.search(rf"\b{global_name}\b", dialog_code), global_name)


if __name__ == "__main__":
    unittest.main()

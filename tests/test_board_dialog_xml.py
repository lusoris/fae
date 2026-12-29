# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check mod/gui/FaeBoardDialog.xml and mod/gui/FaeProfiles.xml against lua/fae/BoardDialog.lua."""

from __future__ import annotations

import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIALOG_XML = ROOT / "mod" / "gui" / "FaeBoardDialog.xml"
PROFILES_XML = ROOT / "mod" / "gui" / "FaeProfiles.xml"
DIALOG_LUA = ROOT / "lua" / "fae" / "BoardDialog.lua"

CALLBACK_ATTRS = ("onClick", "onOpen", "onClose", "onCreate")
FORBIDDEN_ATTRS = ("onDoubleClick",)
STOCK_BUTTON_ACTIONS = {
    "buttonOK": "MENU_ACCEPT",
    "buttonCancel": "MENU_CANCEL",
    "buttonActivate": "MENU_ACTIVATE",
    "buttonBack": "MENU_BACK",
}
INTERNAL_FIELDS = frozenset({"items", "name"})


def strip_lua_comments(source: str) -> str:
    """Return Lua source with line comments removed."""
    return re.sub(r"(?m)--.*$", "", source)


def lua_dialog_methods(code: str) -> set[str]:
    """Return the method names defined on Dialog in BoardDialog.lua."""
    return set(re.findall(r"\bfunction\s+Dialog[:.]([A-Za-z_]\w*)\s*\(", code))


def lua_used_ids(code: str, methods: set[str]) -> set[str]:
    """Return the controller field ids read as self.<id> in BoardDialog.lua."""
    fields = set(re.findall(r"\bself\.([A-Za-z_]\w*)\b", code))
    return fields - methods - INTERNAL_FIELDS


def lua_cell_names(code: str) -> set[str]:
    """Return the ListItem Text names declared in BoardDialog.lua's COLUMNS table."""
    match = re.search(r"\bCOLUMNS\s*=\s*\{([^}]*)\}", code)
    if match is None:
        return set()
    return set(re.findall(r'"([A-Za-z_]\w*)"', match.group(1)))


def parse_xml(xml_text: str, label: str) -> tuple[ET.Element | None, list[str]]:
    """Parse xml_text without DTD/ENTITY declarations; return (root, faults)."""
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        return None, [f"{label}: DTD or ENTITY declaration is forbidden"]
    try:
        return ET.fromstring(xml_text), []
    except ET.ParseError as exc:
        return None, [f"{label}: parse error: {exc}"]


def check_no_l10n(dialog_text: str, profiles_text: str) -> list[str]:
    """Refuse any $l10n_ token in either XML document."""
    faults: list[str] = []
    if "$l10n_" in dialog_text:
        faults.append("FaeBoardDialog.xml: contains $l10n_")
    if "$l10n_" in profiles_text:
        faults.append("FaeProfiles.xml: contains $l10n_")
    return faults


def defined_profiles(profiles_root: ET.Element) -> tuple[set[str], list[str]]:
    """Return (defined profile names, faults) from FaeProfiles.xml."""
    faults: list[str] = []
    if profiles_root.tag != "GUIProfiles":
        faults.append(f"FaeProfiles.xml: unexpected root tag {profiles_root.tag!r}")
    defined: set[str] = set()
    for node in profiles_root.findall("Profile"):  # bound: Profile elements in FaeProfiles.xml
        name = node.get("name", "").strip()
        if not name:
            faults.append("FaeProfiles.xml: Profile missing name")
        elif name in defined:
            faults.append(f"FaeProfiles.xml: duplicate Profile {name}")
        else:
            defined.add(name)
    return defined, faults


def check_callbacks_and_profiles(
    dialog_root: ET.Element, methods: set[str], profiles: set[str],
) -> list[str]:
    """Check callback attributes against BoardDialog.lua and own fae* profiles against FaeProfiles.xml."""
    faults: list[str] = []
    if dialog_root.tag != "GUI":
        faults.append(f"FaeBoardDialog.xml: unexpected root tag {dialog_root.tag!r}")
    for elem in dialog_root.iter():  # bound: XML elements in FaeBoardDialog.xml
        for forbidden in FORBIDDEN_ATTRS:  # bound: forbidden callback attributes
            if forbidden in elem.attrib:
                faults.append(f"FaeBoardDialog.xml: forbidden attribute {forbidden}")
        for attr in CALLBACK_ATTRS:  # bound: four callback attribute names
            target = elem.get(attr)
            if target is not None and target != "onClickBack" and target not in methods:
                faults.append(f"FaeBoardDialog.xml: unknown {attr} method {target!r}")
        profile = elem.get("profile", "")
        if profile.lower().startswith("fae") and profile not in profiles:
            faults.append(f"FaeBoardDialog.xml: undefined own profile {profile!r}")
    return faults


def check_ids_and_cells(
    dialog_root: ET.Element, expected_ids: set[str], expected_cells: set[str],
) -> list[str]:
    """Check that every id and ListItem Text name used by BoardDialog.lua exists in FaeBoardDialog.xml."""
    faults: list[str] = []
    xml_ids: set[str] = set()
    for elem in dialog_root.iter():  # bound: XML elements in FaeBoardDialog.xml
        elem_id = elem.get("id")
        if elem_id is not None:
            if elem_id in xml_ids:
                faults.append(f"FaeBoardDialog.xml: duplicate id {elem_id!r}")
            xml_ids.add(elem_id)
    for elem in dialog_root.iter():  # bound: XML elements in FaeBoardDialog.xml
        data_id = elem.get("dataElementId")
        if data_id is not None and data_id not in xml_ids:
            faults.append(f"FaeBoardDialog.xml: missing dataElementId target {data_id!r}")
    for missing_id in sorted(expected_ids - xml_ids):  # bound: ids in BoardDialog.lua
        faults.append(f"FaeBoardDialog.xml: missing id {missing_id!r}")
    cell_texts = {
        node.get("name", "")
        for node in dialog_root.findall(".//ListItem/Text")
        if node.get("name")
    }
    for missing_cell in sorted(expected_cells - cell_texts):  # bound: columns in BoardDialog.lua
        faults.append(f"FaeBoardDialog.xml: missing ListItem Text name {missing_cell!r}")
    return faults


def check_buttons(dialog_root: ET.Element) -> list[str]:
    """Require five Button elements with five distinct menu input actions."""
    faults: list[str] = []
    buttons = dialog_root.findall(".//Button")
    if len(buttons) != 5:
        faults.append(f"FaeBoardDialog.xml: expected 5 buttons, found {len(buttons)}")
    actions: list[str] = []
    for index, button in enumerate(buttons, start=1):  # bound: Button elements in FaeBoardDialog.xml
        profile = button.get("profile", "")
        action = button.get("inputAction") or STOCK_BUTTON_ACTIONS.get(profile, "")
        if not action:
            faults.append(f"FaeBoardDialog.xml: button {index} has no menu input action")
        else:
            actions.append(action)
    if len(buttons) == 5 and len(set(actions)) != 5:
        faults.append(f"FaeBoardDialog.xml: expected 5 distinct menu actions, got {actions!r}")
    return faults


def validate_dialog(dialog_text: str, profiles_text: str, lua_text: str) -> list[str]:
    """Validate FaeBoardDialog.xml and FaeProfiles.xml against BoardDialog.lua; return all faults."""
    faults = check_no_l10n(dialog_text, profiles_text)
    dialog_root, dialog_faults = parse_xml(dialog_text, "FaeBoardDialog.xml")
    profiles_root, profile_faults = parse_xml(profiles_text, "FaeProfiles.xml")
    faults.extend(dialog_faults)
    faults.extend(profile_faults)
    if dialog_root is None or profiles_root is None:
        return faults
    code = strip_lua_comments(lua_text)
    methods = lua_dialog_methods(code)
    used_ids = lua_used_ids(code, methods)
    cell_names = lua_cell_names(code)
    profiles, defined_faults = defined_profiles(profiles_root)
    faults.extend(defined_faults)
    faults.extend(check_callbacks_and_profiles(dialog_root, methods, profiles))
    faults.extend(check_ids_and_cells(dialog_root, used_ids, cell_names))
    faults.extend(check_buttons(dialog_root))
    return faults


class BoardDialogXmlTest(unittest.TestCase):
    """FaeBoardDialog.xml and FaeProfiles.xml agree with BoardDialog.lua, proven by planted defects."""

    def load_inputs(self) -> tuple[str, str, str]:
        """Read the dialog XML, profiles XML and BoardDialog.lua texts."""
        return (
            DIALOG_XML.read_text(encoding="utf-8"),
            PROFILES_XML.read_text(encoding="utf-8"),
            DIALOG_LUA.read_text(encoding="utf-8"),
        )

    def test_shipped_xml_files_pass_all_checks(self) -> None:
        """Both shipped XML files parse and pass every callback, profile, id, cell, l10n and button check."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        code = strip_lua_comments(lua_text)
        methods = lua_dialog_methods(code)
        self.assertGreaterEqual(len(lua_used_ids(code, methods)), 15)
        self.assertEqual(
            lua_cell_names(code),
            {"cargo", "quantity", "source", "destination", "state", "claimant"},
        )
        self.assertEqual(validate_dialog(dialog_text, profiles_text, lua_text), [])

    def test_planted_xml_parse_errors_fail(self) -> None:
        """Broken XML in either FaeBoardDialog.xml or FaeProfiles.xml is rejected."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        bad_dialog = validate_dialog(dialog_text + "<unclosed>", profiles_text, lua_text)
        self.assertTrue(any("FaeBoardDialog.xml: parse error" in item for item in bad_dialog), bad_dialog)
        bad_profiles = validate_dialog(dialog_text, profiles_text.replace("</GUIProfiles>", ""), lua_text)
        self.assertTrue(any("FaeProfiles.xml: parse error" in item for item in bad_profiles), bad_profiles)

    def test_planted_unknown_and_double_click_callbacks_fail(self) -> None:
        """An unknown onClick/onOpen/onClose/onCreate target or an onDoubleClick attribute is rejected."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        planted_cases = (
            ('onClick="onClickAct"', 'onClick="onClickMissing"', "unknown onClick method 'onClickMissing'"),
            ('onOpen="onOpen"', 'onOpen="onOpenMissing"', "unknown onOpen method 'onOpenMissing'"),
            ('onClose="onClose"', 'onClose="onCloseMissing"', "unknown onClose method 'onCloseMissing'"),
            ('onCreate="onCreate"', 'onCreate="onCreateMissing"', "unknown onCreate method 'onCreateMissing'"),
            ('id="jobList"', 'id="jobList" onDoubleClick="onClickAct"', "forbidden attribute onDoubleClick"),
        )
        for original, replacement, expected in planted_cases:  # bound: five planted callback defects
            with self.subTest(expected=expected):
                self.assertIn(original, dialog_text)
                faults = validate_dialog(dialog_text.replace(original, replacement, 1), profiles_text, lua_text)
                self.assertTrue(any(expected in item for item in faults), faults)

    def test_planted_missing_profile_id_and_cell_name_fail(self) -> None:
        """An undefined fae* profile, missing id or missing ListItem Text name is rejected."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        planted_cases = (
            ('profile="faeList"', 'profile="faeMissingList"', "undefined own profile 'faeMissingList'"),
            ('id="actButton"', 'id="wrongButton"', "missing id 'actButton'"),
            ('id="jobList"', 'id="wrongList"', "missing id 'jobList'"),
            ('name="claimant"', 'name="holder"', "missing ListItem Text name 'claimant'"),
        )
        for original, replacement, expected in planted_cases:  # bound: four planted binding defects
            with self.subTest(expected=expected):
                self.assertIn(original, dialog_text)
                faults = validate_dialog(dialog_text.replace(original, replacement, 1), profiles_text, lua_text)
                self.assertTrue(any(expected in item for item in faults), faults)

    def test_planted_l10n_and_button_action_defects_fail(self) -> None:
        """A $l10n_ reference, wrong button count, or shared menu action across buttons is rejected."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        with_l10n = dialog_text.replace('id="dialogTitle"', 'id="dialogTitle" text="$l10n_fae_title"', 1)
        self.assertIn("FaeBoardDialog.xml: contains $l10n_", validate_dialog(with_l10n, profiles_text, lua_text))
        prof_l10n = profiles_text.replace("</GUIProfiles>", '<!-- $l10n_fae_title --></GUIProfiles>', 1)
        self.assertIn("FaeProfiles.xml: contains $l10n_", validate_dialog(dialog_text, prof_l10n, lua_text))
        dup_action = dialog_text.replace(' inputAction="MENU_EXTRA_1"', "", 1)
        dup_faults = validate_dialog(dup_action, profiles_text, lua_text)
        self.assertTrue(any("expected 5 distinct menu actions" in item for item in dup_faults), dup_faults)
        four_buttons = dialog_text.replace(
            '<Button id="backButton" profile="buttonBack" onClick="onClickBack"/>',
            '<Text id="backButton" profile="faeEmptyText"/>',
            1,
        )
        count_faults = validate_dialog(four_buttons, profiles_text, lua_text)
        self.assertTrue(any("expected 5 buttons, found 4" in item for item in count_faults), count_faults)


if __name__ == "__main__":
    unittest.main()

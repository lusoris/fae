# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check mod/gui/BullShiftBoardDialog.xml and mod/gui/BullShiftProfiles.xml against lua/bullshift/BoardDialog.lua."""

from __future__ import annotations

import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIALOG_XML = ROOT / "mod" / "gui" / "BullShiftBoardDialog.xml"
PROFILES_XML = ROOT / "mod" / "gui" / "BullShiftProfiles.xml"
DIALOG_LUA = ROOT / "lua" / "bullshift" / "BoardDialog.lua"

CALLBACK_ATTRS = ("onClick", "onOpen", "onClose", "onCreate")
FORBIDDEN_ATTRS = ("onDoubleClick",)
STOCK_BUTTON_ACTIONS = {
    "buttonOK": "MENU_ACCEPT",
    "buttonCancel": "MENU_CANCEL",
    "buttonActivate": "MENU_ACTIVATE",
    "buttonBack": "MENU_BACK",
}
INTERNAL_FIELDS = frozenset({"clearingId", "displayedStep", "items", "name", "refreshing", "selectionBlocked"})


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
        faults.append("BullShiftBoardDialog.xml: contains $l10n_")
    if "$l10n_" in profiles_text:
        faults.append("BullShiftProfiles.xml: contains $l10n_")
    return faults


def defined_profiles(profiles_root: ET.Element) -> tuple[dict[str, ET.Element], list[str]]:
    """Return (defined profiles by name, faults) from BullShiftProfiles.xml."""
    faults: list[str] = []
    if profiles_root.tag != "GUIProfiles":
        faults.append(f"BullShiftProfiles.xml: unexpected root tag {profiles_root.tag!r}")
    defined: dict[str, ET.Element] = {}
    for node in profiles_root.findall("Profile"):  # bound: Profile elements in BullShiftProfiles.xml
        name = node.get("name", "").strip()
        if not name:
            faults.append("BullShiftProfiles.xml: Profile missing name")
        elif name in defined:
            faults.append(f"BullShiftProfiles.xml: duplicate Profile {name}")
        else:
            defined[name] = node
    return defined, faults


def check_callbacks_and_profiles(
    dialog_root: ET.Element, methods: set[str], profiles: set[str],
) -> list[str]:
    """Check callback attributes against BoardDialog.lua and own bullshift* profiles against BullShiftProfiles.xml."""
    faults: list[str] = []
    if dialog_root.tag != "GUI":
        faults.append(f"BullShiftBoardDialog.xml: unexpected root tag {dialog_root.tag!r}")
    for elem in dialog_root.iter():  # bound: XML elements in BullShiftBoardDialog.xml
        for forbidden in FORBIDDEN_ATTRS:  # bound: forbidden callback attributes
            if forbidden in elem.attrib:
                faults.append(f"BullShiftBoardDialog.xml: forbidden attribute {forbidden}")
        for attr in CALLBACK_ATTRS:  # bound: four callback attribute names
            target = elem.get(attr)
            if target is not None and target != "onClickBack" and target not in methods:
                faults.append(f"BullShiftBoardDialog.xml: unknown {attr} method {target!r}")
        profile = elem.get("profile", "")
        if profile.lower().startswith("bullshift") and profile not in profiles:
            faults.append(f"BullShiftBoardDialog.xml: undefined own profile {profile!r}")
    return faults


def check_ids_and_cells(
    dialog_root: ET.Element, expected_ids: set[str], expected_cells: set[str],
) -> list[str]:
    """Check that every id and ListItem Text name used by BoardDialog.lua exists in BullShiftBoardDialog.xml."""
    faults: list[str] = []
    xml_ids: set[str] = set()
    for elem in dialog_root.iter():  # bound: XML elements in BullShiftBoardDialog.xml
        elem_id = elem.get("id")
        if elem_id is not None:
            if elem_id in xml_ids:
                faults.append(f"BullShiftBoardDialog.xml: duplicate id {elem_id!r}")
            xml_ids.add(elem_id)
    for elem in dialog_root.iter():  # bound: XML elements in BullShiftBoardDialog.xml
        data_id = elem.get("dataElementId")
        if data_id is not None and data_id not in xml_ids:
            faults.append(f"BullShiftBoardDialog.xml: missing dataElementId target {data_id!r}")
    for missing_id in sorted(expected_ids - xml_ids):  # bound: ids in BoardDialog.lua
        faults.append(f"BullShiftBoardDialog.xml: missing id {missing_id!r}")
    cell_texts = {
        node.get("name", "")
        for node in dialog_root.findall(".//ListItem/Text")
        if node.get("name")
    }
    for missing_cell in sorted(expected_cells - cell_texts):  # bound: columns in BoardDialog.lua
        faults.append(f"BullShiftBoardDialog.xml: missing ListItem Text name {missing_cell!r}")
    return faults


def check_buttons(dialog_root: ET.Element) -> list[str]:
    """Require five Button elements with five distinct menu input actions."""
    faults: list[str] = []
    buttons = dialog_root.findall(".//Button")
    if len(buttons) != 5:
        faults.append(f"BullShiftBoardDialog.xml: expected 5 buttons, found {len(buttons)}")
    actions: list[str] = []
    for index, button in enumerate(buttons, start=1):  # bound: Button elements in BullShiftBoardDialog.xml
        profile = button.get("profile", "")
        action = button.get("inputAction") or STOCK_BUTTON_ACTIONS.get(profile, "")
        if not action:
            faults.append(f"BullShiftBoardDialog.xml: button {index} has no menu input action")
        else:
            actions.append(action)
    if len(buttons) == 5 and len(set(actions)) != 5:
        faults.append(f"BullShiftBoardDialog.xml: expected 5 distinct menu actions, got {actions!r}")
    return faults


def parse_px(raw: str | None) -> int | None:
    """Parse a signed integer pixel token such as '8px' or '-10px'."""
    if raw is None:
        return None
    match = re.fullmatch(r"(-?\d+)px", raw.strip())
    return int(match.group(1)) if match is not None else None


def parse_px_pair(raw: str | None) -> tuple[int, int] | None:
    """Parse a two-axis pixel value such as '1060px 320px'."""
    if raw is None:
        return None
    parts = raw.strip().split()
    if len(parts) != 2:
        return None
    first, second = parse_px(parts[0]), parse_px(parts[1])
    if first is None or second is None:
        return None
    return first, second


def profile_value(profile: ET.Element | None, tag: str) -> str | None:
    """Return the 'value' attribute of child ``tag`` on ``profile``, or None."""
    if profile is None:
        return None
    child = profile.find(tag)
    return child.get("value") if child is not None else None


def element_pair(elem: ET.Element, profiles: dict[str, ET.Element], attr: str) -> tuple[int, int] | None:
    """Resolve a two-axis pixel attribute from ``elem`` or its own profile."""
    raw = elem.get(attr)
    if raw is None:
        raw = profile_value(profiles.get(elem.get("profile", "")), attr)
    return parse_px_pair(raw)


def check_content_box(dialog_root: ET.Element, profiles: dict[str, ET.Element]) -> list[str]:
    """Require vertical flow on bullshiftContentBox and children heights plus spacing inside the box height."""
    faults: list[str] = []
    box = dialog_root.find(".//BoxLayout[@profile='bullshiftContentBox']")
    if box is None:
        return ["BullShiftBoardDialog.xml: missing BoxLayout with profile 'bullshiftContentBox'"]
    box_prof = profiles.get("bullshiftContentBox")
    if profile_value(box_prof, "flowDirection") != "vertical":
        faults.append("bullshiftContentBox: flowDirection must be 'vertical'")
    if profile_value(box_prof, "alignmentX") != "center":
        faults.append("bullshiftContentBox: alignmentX must be 'center'")
    box_size = element_pair(box, profiles, "size")
    if box_size is None:
        return faults + ["bullshiftContentBox: missing pixel size"]
    box_width, box_height = box_size
    spacing_raw = profile_value(box_prof, "elementSpacing")
    spacing = parse_px(spacing_raw) if spacing_raw is not None else 0
    if spacing is None or spacing < 0:
        faults.append("bullshiftContentBox: invalid elementSpacing")
        spacing = 0
    children = list(box)
    total_height = max(0, len(children) - 1) * spacing
    for child in children:  # bound: direct children of bullshiftContentBox
        prof_name = child.get("profile", "")
        child_prof = profiles.get(prof_name)
        with_tokens = (child_prof.get("with", "") if child_prof is not None else "").split()
        if "anchorTopCenter" not in with_tokens:
            faults.append(f"{prof_name or child.tag}: missing anchorTopCenter")
        csize = element_pair(child, profiles, "size")
        if csize is None:
            faults.append(f"{prof_name or child.tag}: missing fixed pixel size")
        else:
            if csize[0] <= 0 or csize[0] > box_width:
                faults.append(f"{prof_name or child.tag}: width {csize[0]}px outside box width {box_width}px")
            total_height += csize[1]
    if total_height > box_height:
        faults.append(
            f"bullshiftContentBox: children height plus spacing {total_height}px exceeds box height {box_height}px"
        )
    return faults


def check_list_and_columns(dialog_root: ET.Element, profiles: dict[str, ET.Element]) -> list[str]:
    """Check list/slider profiles and that header and row columns match x/width and end inside the row width."""
    faults: list[str] = []
    for prof_name in ("bullshiftHeaderText", "bullshiftListText"):  # bound: two column text profiles
        prof = profiles.get(prof_name)
        if prof is not None:
            if "anchorTopLeft" not in prof.get("with", "").split():
                faults.append(f"{prof_name}: missing anchorTopLeft")
            if prof.find("absoluteSizeOffset") is not None:
                faults.append(f"{prof_name}: forbidden absoluteSizeOffset")
    header_box = dialog_root.find(".//GuiElement[@profile='bullshiftHeaderBox']")
    list_row = dialog_root.find(".//GuiElement[@profile='bullshiftListRow']")
    if header_box is None or list_row is None:
        return faults + ["BullShiftBoardDialog.xml: missing bullshiftHeaderBox or bullshiftListRow"]
    row_size = element_pair(list_row, profiles, "size")
    header_size = element_pair(header_box, profiles, "size")
    if row_size is None or header_size is None:
        return faults + ["BullShiftBoardDialog.xml: missing pixel size on bullshiftHeaderBox or bullshiftListRow"]
    row_width, row_height = row_size
    if header_size[0] != row_width:
        faults.append(f"bullshiftHeaderBox: width {header_size[0]}px differs from bullshiftListRow width {row_width}px")
    smooth_list = list_row.find("SmoothList")
    list_size = element_pair(smooth_list, profiles, "size") if smooth_list is not None else None
    if list_size is None or list_size[0] > row_width or list_size[1] > row_height:
        faults.append("bullshiftList: size exceeds bullshiftListRow")
    slider_box = list_row.find("ThreePartBitmap")
    slider_prof = profiles.get(slider_box.get("profile", "")) if slider_box is not None else None
    if (
        slider_prof is None
        or slider_prof.get("extends") != "fs25_listSliderBox"
        or "anchorTopRight" not in slider_prof.get("with", "").split()
    ):
        faults.append("BullShiftBoardDialog.xml: slider box must extend fs25_listSliderBox with anchorTopRight")
    faults.extend(
        check_column_alignment(header_box.findall("Text"), list_row.findall(".//ListItem/Text"), profiles, row_width)
    )
    return faults


def check_column_alignment(
    headers: list[ET.Element],
    cells: list[ET.Element],
    profiles: dict[str, ET.Element],
    row_width: int,
) -> list[str]:
    """Require identical x and width on header and row columns and every column ending within row_width."""
    if len(headers) != len(cells) or not headers:
        return [f"BullShiftBoardDialog.xml: header column count {len(headers)} != row column count {len(cells)}"]
    faults: list[str] = []
    for h_elem, r_elem in zip(headers, cells):  # bound: Text columns in header and ListItem
        col = r_elem.get("name") or h_elem.get("id", "?")
        h_pos, h_size = element_pair(h_elem, profiles, "position"), element_pair(h_elem, profiles, "size")
        r_pos, r_size = element_pair(r_elem, profiles, "position"), element_pair(r_elem, profiles, "size")
        if h_pos is None or h_size is None or r_pos is None or r_size is None:
            faults.append(f"BullShiftBoardDialog.xml: column {col!r} missing pixel position or size")
            continue
        if (h_pos[0], h_size[0]) != (r_pos[0], r_size[0]):
            faults.append(
                f"BullShiftBoardDialog.xml: column {col!r} header (x={h_pos[0]}px, w={h_size[0]}px) "
                f"differs from row (x={r_pos[0]}px, w={r_size[0]}px)"
            )
        for label, x_pos, width in (("header", h_pos[0], h_size[0]), ("row", r_pos[0], r_size[0])):  # bound: 2 rows
            if x_pos < 0 or width <= 0 or x_pos + width > row_width:
                faults.append(
                    f"BullShiftBoardDialog.xml: {label} column {col!r} ends at {x_pos + width}px "
                    f"outside row width {row_width}px"
                )
    return faults


def validate_dialog(dialog_text: str, profiles_text: str, lua_text: str) -> list[str]:
    """Validate BullShiftBoardDialog.xml and BullShiftProfiles.xml against BoardDialog.lua; return all faults."""
    faults = check_no_l10n(dialog_text, profiles_text)
    dialog_root, dialog_faults = parse_xml(dialog_text, "BullShiftBoardDialog.xml")
    profiles_root, profile_faults = parse_xml(profiles_text, "BullShiftProfiles.xml")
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
    faults.extend(check_callbacks_and_profiles(dialog_root, methods, set(profiles)))
    faults.extend(check_ids_and_cells(dialog_root, used_ids, cell_names))
    faults.extend(check_buttons(dialog_root))
    faults.extend(check_content_box(dialog_root, profiles))
    faults.extend(check_list_and_columns(dialog_root, profiles))
    return faults


class BoardDialogXmlTest(unittest.TestCase):
    """BullShiftBoardDialog.xml and BullShiftProfiles.xml agree with BoardDialog.lua, proven by planted defects."""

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
        """Broken XML in either BullShiftBoardDialog.xml or BullShiftProfiles.xml is rejected."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        bad_dialog = validate_dialog(dialog_text + "<unclosed>", profiles_text, lua_text)
        self.assertTrue(any("BullShiftBoardDialog.xml: parse error" in item for item in bad_dialog), bad_dialog)
        bad_profiles = validate_dialog(dialog_text, profiles_text.replace("</GUIProfiles>", ""), lua_text)
        self.assertTrue(any("BullShiftProfiles.xml: parse error" in item for item in bad_profiles), bad_profiles)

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
        """An undefined bullshift* profile, missing id or missing ListItem Text name is rejected."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        planted_cases = (
            ('profile="bullshiftList"', 'profile="bullshiftMissingList"', "undefined own profile 'bullshiftMissingList'"),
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
        with_l10n = dialog_text.replace('id="dialogTitle"', 'id="dialogTitle" text="$l10n_bullshift_title"', 1)
        self.assertIn("BullShiftBoardDialog.xml: contains $l10n_", validate_dialog(with_l10n, profiles_text, lua_text))
        prof_l10n = profiles_text.replace("</GUIProfiles>", '<!-- $l10n_bullshift_title --></GUIProfiles>', 1)
        self.assertIn("BullShiftProfiles.xml: contains $l10n_", validate_dialog(dialog_text, prof_l10n, lua_text))
        dup_action = dialog_text.replace(' inputAction="MENU_EXTRA_1"', "", 1)
        dup_faults = validate_dialog(dup_action, profiles_text, lua_text)
        self.assertTrue(any("expected 5 distinct menu actions" in item for item in dup_faults), dup_faults)
        four_buttons = dialog_text.replace(
            '<Button id="backButton" profile="buttonBack" onClick="onClickBack"/>',
            '<Text id="backButton" profile="bullshiftEmptyText"/>',
            1,
        )
        count_faults = validate_dialog(four_buttons, profiles_text, lua_text)
        self.assertTrue(any("expected 5 buttons, found 4" in item for item in count_faults), count_faults)

    def test_planted_layout_and_column_defects_fail(self) -> None:
        """Non-vertical flow, overflowing child heights, mismatched x/width, or column overflow fails."""
        dialog_text, profiles_text, lua_text = self.load_inputs()
        profile_cases = (
            ('<flowDirection value="vertical"/>', '<flowDirection value="horizontal"/>',
             "bullshiftContentBox: flowDirection must be 'vertical'"),
            ('<flowDirection value="vertical"/>', "",
             "bullshiftContentBox: flowDirection must be 'vertical'"),
            ('<size value="1060px 320px"/>', '<size value="1060px 341px"/>',
             "exceeds box height 500px"),
            ('<elementSpacing value="8px"/>', '<elementSpacing value="14px"/>',
             "exceeds box height 500px"),
            ('extends="fs25_listSliderBox" with="anchorTopRight"', 'extends="fs25_listSliderBox"',
             "slider box must extend fs25_listSliderBox with anchorTopRight"),
            ('<textOffset value="8px 0px"/>', '<textOffset value="8px 0px"/><absoluteSizeOffset value="80px 0px"/>',
             "forbidden absoluteSizeOffset"),
        )
        for original, replacement, expected in profile_cases:  # bound: six planted profile layout defects
            with self.subTest(expected=expected, original=original):
                self.assertIn(original, profiles_text)
                faults = validate_dialog(dialog_text, profiles_text.replace(original, replacement, 1), lua_text)
                self.assertTrue(any(expected in item for item in faults), faults)
        bad_x = dialog_text.replace(
            '<Text name="claimant" profile="bullshiftListText" position="920px 0px" size="140px 32px"/>',
            '<Text name="claimant" profile="bullshiftListText" position="900px 0px" size="140px 32px"/>',
            1,
        )
        bad_x_faults = validate_dialog(bad_x, profiles_text, lua_text)
        self.assertTrue(any("column 'claimant' header" in item for item in bad_x_faults), bad_x_faults)
        bad_w = dialog_text.replace(
            '<Text name="claimant" profile="bullshiftListText" position="920px 0px" size="140px 32px"/>',
            '<Text name="claimant" profile="bullshiftListText" position="920px 0px" size="120px 32px"/>',
            1,
        )
        bad_w_faults = validate_dialog(bad_w, profiles_text, lua_text)
        self.assertTrue(any("column 'claimant' header" in item for item in bad_w_faults), bad_w_faults)
        overflow = dialog_text.replace(
            'id="claimantHeader" profile="bullshiftHeaderText" position="920px 0px" size="140px 28px"',
            'id="claimantHeader" profile="bullshiftHeaderText" position="920px 0px" size="141px 28px"',
            1,
        ).replace(
            'name="claimant" profile="bullshiftListText" position="920px 0px" size="140px 32px"',
            'name="claimant" profile="bullshiftListText" position="920px 0px" size="141px 32px"',
            1,
        )
        overflow_faults = validate_dialog(overflow, profiles_text, lua_text)
        self.assertFalse(any("differs from row" in item for item in overflow_faults), overflow_faults)
        self.assertTrue(
            any("ends at 1061px outside row width 1060px" in item for item in overflow_faults),
            overflow_faults,
        )

    def test_parse_px_requires_full_token(self) -> None:
        """Signed integer pixel tokens parse; trailing characters or non-px units return None."""
        self.assertEqual((parse_px("8px"), parse_px(" -10px\n"), parse_px("0px")), (8, -10, 0))
        for bad in (None, "", "px", "8", "8em", "12.5px", "8pxextra", "8px\nextra"):  # bound: eight bad tokens
            self.assertIsNone(parse_px(bad), bad)


if __name__ == "__main__":
    unittest.main()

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
LUA_KEYWORDS = frozenset({"and", "or", "not", "true", "false", "nil"})


def parse() -> ET.Element:
    """Return the root element of modDesc.xml."""
    return ET.parse(MOD_DESC).getroot()


def source_files(root: ET.Element) -> list[str]:
    """Return the sourceFile paths in load order."""
    return [node.get("filename", "") for node in root.findall("extraSourceFiles/sourceFile")]


def code_of(path: pathlib.Path) -> str:
    """Return a Lua file without its line comments."""
    return re.sub(r"(?m)--.*$", "", path.read_text(encoding="utf-8"))


def prefix_bindings(code: str) -> dict[str, str]:
    """Return local constant names bound to a fae_*_ key prefix literal."""
    prefixes: dict[str, str] = {}
    declarations = re.findall(r"(?m)^\s*local\s+(?!function\b)([A-Za-z_][\w,\s]*)=\s*(.+)$", code)
    for lhs, rhs in declarations:  # bound: local declarations in file
        names = [part.strip() for part in lhs.split(",")]
        values = [part.strip() for part in rhs.split(",")]
        for name, value in zip(names, values):  # bound: bindings in declaration
            match = re.fullmatch(r'"(fae_[a-z_]+_)"', value)
            if match:
                prefixes[name] = match.group(1)
    return prefixes


def expr_suffixes(expr: str, scope: str) -> set[str]:
    """Return key suffixes produced by a Lua concatenation or fallback expression in scope."""
    cleaned = re.sub(r'[~=]=\s*"[^"]*"', "", expr)
    suffixes = set(re.findall(r'"([a-z_]*[a-z])"', cleaned))
    unquoted = re.sub(r'"[^"]*"', "", cleaned)
    idents: list[str] = []
    for ident in re.findall(r"(?<![.\w])([A-Za-z_]\w*)(?!\w)(?!\s*[.(])", unquoted):  # bound: identifiers in expr
        if ident not in LUA_KEYWORDS:
            idents.append(ident)
    guard_lines: list[str] = []
    for name in idents:  # bound: non-keyword identifiers in expr
        guard_lines.extend(re.findall(rf"(?m)^\s*local\s+{re.escape(name)}\s*=[^\n]*", scope))
    guards = "\n".join(guard_lines)
    for ident in idents:  # bound: non-keyword identifiers in expr
        suffixes.update(re.findall(rf'(?<!\.)\b{re.escape(ident)}\s*==\s*"([a-z_]*[a-z])"', guards))
    return suffixes


def lua_keys_in(code: str) -> set[str]:
    """Return literal and prefix-concatenated fae_ l10n keys referenced by uncommented Lua code."""
    keys = set(re.findall(r'"(fae_[a-z_]*[a-z])"', code))
    prefixes = prefix_bindings(code)
    if not prefixes:
        return keys
    scopes = re.findall(r"(?ms)^(?:local\s+)?function\b.*?^end\b", code) or [code]
    helpers: list[tuple[str, int, str]] = []
    for block in scopes:  # bound: top-level function scopes
        header = re.match(r"(?:local\s+)?function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)", block)
        params = [p.strip() for p in header.group(2).split(",") if p.strip()] if header else []
        for ident, prefix in prefixes.items():  # bound: prefix bindings in file
            pattern = rf'\b{re.escape(ident)}\s*\.\.\s*(\([^)]*\)|"[^"]*"|[A-Za-z_]\w*)'
            for expr in re.findall(pattern, block):  # bound: concatenations in scope
                if header and expr in params:
                    helpers.append((header.group(1), params.index(expr), prefix))
                else:
                    keys.update(prefix + suffix for suffix in expr_suffixes(expr, block))
    for block in scopes:  # bound: top-level function scopes
        body = re.sub(r"^(?:local\s+)?function\s+[^(]*\([^)]*\)", "", block, count=1)
        for fn_name, index, prefix in helpers:  # bound: prefix helper functions
            for raw_args in re.findall(rf"\b{re.escape(fn_name)}\s*\(([^()]*)\)", body):  # bound: calls in scope
                parts = [part.strip() for part in raw_args.split(",")]
                if index < len(parts):
                    keys.update(prefix + suffix for suffix in expr_suffixes(parts[index], body))
    return keys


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

    def test_u_turn_instructions(self) -> None:
        """The turn-around line names the distance in English and German."""
        turn = l10n_texts(parse())["fae_drive_u_turn"]
        self.assertEqual(turn.findtext("en"), "Turn around in %s")
        self.assertEqual(turn.findtext("de"), "In %s wenden")

    def test_game_font_covers_translations_and_lua_literals(self) -> None:
        """Check each displayed line, including literals outside the translation table."""
        unsupported = re.compile(r"[^ -~\xa0-\xff]")
        self.assertRegex("↶ 20 m", unsupported)
        root = parse()
        for language in LANGUAGES:  # bound: two languages
            for node in root.iter(language):  # bound: modDesc elements
                text = node.text or ""
                if node is root.find(f"description/{language}"):
                    text = text.replace("\n", "")  # Paragraph breaks in the multiline mod description.
                self.assertNotRegex(text, unsupported, language)
        for path in SOURCE.glob("*.lua"):  # bound: shipped Lua files
            for line in code_of(path).split("\n"):  # bound: source lines
                self.assertNotRegex(line, unsupported, path.name)

    def test_every_key_the_lua_asks_for_exists(self) -> None:
        """Each literal or concatenated fae_ key of the Lua files is an l10n entry, without duplicates or unused."""
        asked: set[str] = set()
        for path in SOURCE.glob("*.lua"):  # bound: Lua files
            code = code_of(path)
            asked.update(lua_keys_in(code))
            # AutoShell appends the registered driver name for every non-native driving line.
            if path.name.endswith("Driver.lua"):
                for name in re.findall(r'local driver = \{ name = "([a-z]+)"', code):  # bound: driver declarations
                    if name != "native":
                        asked.add(f"fae_auto_driving_{name}")
        self.assertIn("fae_title", asked)
        self.assertIn("fae_dialog_title", asked)
        self.assertIn("fae_job", asked)
        self.assertIn("fae_auto_driving", asked)
        self.assertIn("fae_auto_ended", asked)
        self.assertIn("fae_auto_driving_autodrive", asked)
        root = parse()
        texts = l10n_texts(root)
        self.assertEqual(sorted(asked - set(texts)), [])
        self.assertEqual(check_l10n_entries(root, asked), [])
        driving = texts["fae_auto_driving_autodrive"]
        self.assertEqual(driving.findtext("en"), "AutoDrive is driving the job")
        self.assertEqual(driving.findtext("de"), "AutoDrive fährt den Auftrag")
        self.assertEqual(texts["fae_job"].findtext("en"), "job")
        self.assertEqual(texts["fae_job"].findtext("de"), "Auftrag")
        snippet = (
            'local AUTO = "fae_auto_"\n'
            "local function reason(d, fb)\n    return AUTO .. fb\nend\n"
            'local function run(s)\n    local ok = s == "ended"\n'
            '    return AUTO .. (s == "skip" and "idle" or "busy"), reason(s, ok and s or "poll")\nend\n'
        )
        collected = lua_keys_in(snippet)
        self.assertEqual(collected, {"fae_auto_idle", "fae_auto_busy", "fae_auto_ended", "fae_auto_poll"})
        duplicate = ET.fromstring('<modDesc><l10n><text name="fae_a"/><text name="fae_a"/></l10n></modDesc>')
        self.assertIn("duplicate l10n entry: fae_a", check_l10n_entries(duplicate, {"fae_a"}))
        unused = ET.fromstring('<modDesc><l10n><text name="fae_unused"/></l10n></modDesc>')
        self.assertIn("unused l10n entry: fae_unused", check_l10n_entries(unused, set()))
        unused_auto = ET.fromstring('<modDesc><l10n><text name="fae_auto_unused"/></l10n></modDesc>')
        self.assertIn("unused l10n entry: fae_auto_unused", check_l10n_entries(unused_auto, collected))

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

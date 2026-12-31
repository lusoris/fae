# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Positive, negative, and boundary tests for tools/release_pack/mod_desc.py on packed mod zips.

Most cases commit a modDesc.xml into the fixture repository of test_release_mod_zip.py, pack it with pack.main and
run mod_desc.main on the zip: refusals assert exit status 2 and one stderr line. Cases a commit cannot produce (a
damaged zip, a zip without modDesc.xml, a nested script entry) are written as zip files here.
"""

from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock
import zipfile

import test_release_mod_zip as zips
import tool_loader

mod_desc_tool = tool_loader.load_tool("tools/release_pack/mod_desc.py")
TOOL = zips.fixtures.PACK_SCRIPT.parent / "mod_desc.py"
TOOL_TIMEOUT_S = 30
mod_desc = zips.mod_desc
SOURCE_LINE = zips.SOURCE_LINE


def run_tool(args: list[str], environ: dict[str, str]) -> tuple[int, str, str]:
    """Run mod_desc.main with environ as the process environment and return status, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, environ, clear=True):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod_desc_tool.main(args)
    return code, out.getvalue(), err.getvalue()


@unittest.skipIf(zips.fixtures.GIT is None, "git is required on PATH to test tools/release_pack/mod_desc.py")
class ModDescTests(zips.RepoFixture):
    """Verify each refusal of the modDesc.xml checks and the passing cases."""

    def check(self, ref_name: str | None = None) -> tuple[int, str, str]:
        """Pack the committed tree, which must succeed, and run mod_desc on the zip."""
        code, err, out_dir = self.build(ref_name)
        self.assertEqual(code, 0, err)
        env = dict(zips.fixtures.FIXTURE_ENV)
        if ref_name is not None:
            env["GITHUB_REF_NAME"] = ref_name
        return run_tool([str(out_dir / "FS25_BullShift.zip")], env)

    def assert_ok(self, ref_name: str | None = None) -> None:
        """Assert the packed zip passes with exit 0 and one line."""
        self.assertEqual(self.check(ref_name), (0, "mod description ok: modDesc.xml\n", ""))

    def assert_line(self, result: tuple[int, str, str], expected: str) -> None:
        """Assert exit status 2, no stdout and one 'release-pack: ' line holding expected."""
        code, out, err = result
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("release-pack: "), err)
        self.assertIn(expected, err)

    def assert_rejected(self, expected: str, ref_name: str | None = None) -> None:
        """Assert the packed zip is refused with expected."""
        self.assert_line(self.check(ref_name), expected)

    def make_zip(self, entries: dict[str, str]) -> Path:
        """Write a zip holding entries and return its path."""
        path = self.base / "made.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, text in entries.items():  # bound: the entries of one case
                archive.writestr(name, text)
        return path

    def test_pack_then_check_as_commands(self) -> None:
        """Positive: the zip pack.py writes for a fixture commit passes mod_desc.py, both run as commands."""
        out_dir = self.base / "dist-cli"
        env = {**zips.fixtures.FIXTURE_ENV, "GITHUB_REF_NAME": "v1.2.3"}
        commands = (
            [str(zips.fixtures.PACK_SCRIPT), "--out", str(out_dir)],
            [str(TOOL), str(out_dir / "FS25_BullShift.zip")],
        )
        for command in commands:  # bound: two commands
            result = subprocess.run(
                [sys.executable, "-I", *command], cwd=self.repo, env=env, capture_output=True, text=True,
                encoding="utf-8", timeout=TOOL_TIMEOUT_S, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_unheld_source_file_or_icon_name_refused(self) -> None:
        """Negative: a sourceFile or iconFilename naming a file outside the zip is refused."""
        cases = (
            (mod_desc(sources=SOURCE_LINE + '<sourceFile filename="lua/bullshift/Gone.lua"/>'), "'lua/bullshift/Gone.lua'"),
            (mod_desc(sources=SOURCE_LINE + "<sourceFile/>"), "''"),
            (mod_desc(icon="<iconFilename>gone.dds</iconFilename>"), "'gone.dds'"),
        )
        for document, name in cases:  # bound: three documents
            with self.subTest(name=name):
                self.write("mod/modDesc.xml", document)
                self.commit()
                self.assert_rejected(f"names a file the mod zip does not hold: {name}")

    def test_lua_file_without_source_file_refused(self) -> None:
        """Negative: a .lua entry under lua/bullshift, direct or nested, that no sourceFile names is refused."""
        self.write("lua/bullshift/Extra.lua", "return {}\n")
        self.commit()
        self.assert_rejected("names 'lua/bullshift/Extra.lua'")
        # pack.py writes no nested script, so this entry only reaches the check in a zip made by other means.
        rel = "lua/bullshift/deep/Nested.lua"
        made = self.make_zip({"modDesc.xml": mod_desc(icon="", sources=""), rel: "return {}\n"})
        self.assert_line(run_tool([str(made)], {}), f"names {rel!r}")

    def test_version_must_be_four_numeric_parts(self) -> None:
        """Negative: missing, repeated, short, long, padded or non-numeric versions are refused."""
        texts = ("1.2.3", "1.2.3.4.5", "1.2.3.a", "v1.2.3.4", " 1.2.3.4", "")
        documents = [mod_desc(version=f"<version>{text}</version>") for text in texts]
        documents.append(mod_desc(version=""))
        documents.append(mod_desc(version="<version>1.2.3.0</version>" * 2))
        for document in documents:  # bound: eight documents
            with self.subTest(document=document):
                self.write("mod/modDesc.xml", document)
                self.commit()
                self.assert_rejected("needs one version of four numeric parts")

    def test_tag_build_compares_the_first_three_parts(self) -> None:
        """Positive and negative: suffixes after '-' or '+' are ignored; any other difference is refused."""
        matching = ("v1.2.3", "1.2.3", "v1.2.3-rc.1", "v1.2.3+build.7", "v1.2.3-rc.1+build.7")
        for ref_name in matching:  # bound: five tags
            with self.subTest(ref_name=ref_name):
                self.assert_ok(ref_name)
        refused = ("v1.2.4", "v1.2.4-rc.1", "v1.2", "v1.2.3.0", "v1.2.3rc1", "vv1.2.3")
        for ref_name in refused:  # bound: six tags
            with self.subTest(ref_name=ref_name):
                whole = ref_name.removeprefix("v")
                self.assert_rejected(f"does not match tag version {whole!r}", ref_name)

    def test_without_ref_name_the_version_is_not_compared(self) -> None:
        """Positive: an untagged build accepts any four-part version."""
        self.write("mod/modDesc.xml", mod_desc(version="<version>9.8.7.6</version>"))
        self.commit()
        self.assert_ok()

    def test_doctype_entity_non_utf8_and_malformed_xml_refused(self) -> None:
        """Negative: declarations (also inside a comment), UTF-16 and broken XML are refused."""
        cases = (
            (mod_desc(head="<!DOCTYPE modDesc>").encode("utf-8"), "DOCTYPE or ENTITY"),
            (mod_desc(head="<!-- <!ENTITY a 'b'> -->").encode("utf-8"), "DOCTYPE or ENTITY"),
            (mod_desc(head="<!DOCTYPE modDesc>").encode("utf-16"), "is not UTF-8"),
            (b"<modDesc>", "is not well-formed"),
        )
        for data, expected in cases:  # bound: four documents
            with self.subTest(expected=expected, data=data[:24]):
                (self.repo / "mod" / "modDesc.xml").write_bytes(data)
                self.commit()
                self.assert_rejected(expected)

    def test_parser_refuses_a_doctype_when_the_text_scan_is_bypassed(self) -> None:
        """Negative: with no scan markers the parser still refuses a DOCTYPE document."""
        self.write("mod/modDesc.xml", mod_desc(head="<!DOCTYPE modDesc>"))
        self.commit()
        with mock.patch.object(mod_desc_tool, "DECLARATION_MARKERS", ()):
            self.assert_rejected("holds a forbidden XML construct: DTDForbidden")

    def test_mod_desc_size_boundary(self) -> None:
        """Boundary: modDesc.xml of exactly 1 MiB passes; one byte more is refused."""
        self.assertEqual(mod_desc_tool.MAX_XML_BYTES, 1024 * 1024)
        padding = mod_desc_tool.MAX_XML_BYTES - len(mod_desc()) - len("<!---->")
        self.write("mod/modDesc.xml", mod_desc(head=f"<!--{'a' * padding}-->"))
        self.commit()
        self.assert_ok()
        self.write("mod/modDesc.xml", mod_desc(head=f"<!--{'a' * (padding + 1)}-->"))
        self.commit()
        self.assert_rejected("modDesc.xml exceeds 1048576 bytes")

    def test_unreadable_zip_refused_with_one_line(self) -> None:
        """Negative: a missing file, a non-zip, a truncated zip and a zip without modDesc.xml are refused."""
        whole = self.make_zip({"modDesc.xml": mod_desc(icon="", sources="")}).read_bytes()
        (self.base / "text.zip").write_text("not a zip\n", encoding="utf-8")
        (self.base / "cut.zip").write_bytes(whole[: len(whole) // 2])
        for name in ("absent.zip", "text.zip", "cut.zip"):  # bound: three paths
            with self.subTest(name=name):
                self.assert_line(run_tool([str(self.base / name)], {}), f"cannot read mod zip {name!r}")
        made = self.make_zip({"icon.dds": "icon\n"})
        self.assert_line(run_tool([str(made)], {}), "no modDesc.xml in the mod zip")

    def test_zip_entry_limit_boundary(self) -> None:
        """Boundary: 512 entries pass; 513 are refused."""
        entries = {"modDesc.xml": mod_desc(icon="", sources="")}
        entries.update({f"extra/{index}.txt": "x" for index in range(511)})
        self.assertEqual(run_tool([str(self.make_zip(entries))], {})[0], 0)
        entries["extra/over.txt"] = "x"
        self.assert_line(run_tool([str(self.make_zip(entries))], {}), "mod zip exceeds 512 entries")

    def test_argument_count_refused(self) -> None:
        """Negative: no argument or two arguments are refused."""
        for args in ([], ["a.zip", "b.zip"]):  # bound: two argument lists
            with self.subTest(args=args):
                self.assert_line(run_tool(args, {}), "usage: mod_desc.py <mod zip>")


if __name__ == "__main__":
    unittest.main()

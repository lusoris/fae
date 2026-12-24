# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Positive, negative, and boundary tests for tools/release_pack/mod_zip.py through pack.py.

Each case commits a small mod/ and lua/fae tree into a throwaway Git repository (the
isolated environment of test_release_pack.py) and runs pack.main on it. Refusal cases
assert exit status 2, the refusal text and that no --out directory was created.
"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

import test_release_pack as fixtures

pack = fixtures.pack
mod_zip = pack.mod_zip

SOURCE_LINE = '<sourceFile filename="lua/fae/Main.lua"/>'
ICON_LINE = "<iconFilename>icon.dds</iconFilename>"
ENTRY_NAMES = ["LICENSE.txt", "icon.dds", "lua/fae/Main.lua", "modDesc.xml"]
LICENSE_SOURCE = "LICENSES/EUPL-1.2.txt"
LICENSE_TEXT = "licence text\n"


def mod_desc(
    version: str = "<version>1.2.3.0</version>", icon: str = ICON_LINE, sources: str = SOURCE_LINE, head: str = "",
) -> str:
    """Return a modDesc.xml document assembled from the given fragments."""
    return f"{head}<modDesc>{version}{icon}<extraSourceFiles>{sources}</extraSourceFiles></modDesc>\n"


@unittest.skipIf(fixtures.GIT is None, "git is required on PATH to test tools/release_pack/mod_zip.py")
class ModZipTests(unittest.TestCase):
    """Verify the mod zip content, byte equality, limits and each refusal."""

    def setUp(self) -> None:
        """Create and commit a throwaway repository holding a manifest and a minimal mod."""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.base = Path(temp_dir.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        fixtures.run_git(self.repo, "init", "-q", "--template=")
        self.write("handoff/MANIFEST.json", fixtures.SAMPLE_MANIFEST.decode("utf-8"))
        self.write("mod/modDesc.xml", mod_desc())
        self.write("mod/icon.dds", "icon\n")
        self.write("lua/fae/Main.lua", "return {}\n")
        self.write(LICENSE_SOURCE, LICENSE_TEXT)
        self.commit()
        self.runs = 0

    def write(self, rel: str, text: str) -> None:
        """Write one repository file with LF endings, creating its folders."""
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self) -> None:
        """Stage every change and create one unsigned fixture commit."""
        fixtures.run_git(self.repo, "add", "-A")
        fixtures.run_git(self.repo, *fixtures.GIT_COMMIT_IDENTITY, "commit", "-qm", "fixture")

    def build(self, ref_name: str | None = None) -> tuple[int, str, Path]:
        """Run pack.main into a fresh --out and return exit status, stderr text and the out path."""
        self.runs += 1
        out_dir = self.base / f"dist-{self.runs}"
        env = dict(fixtures.FIXTURE_ENV)
        if ref_name is not None:
            env["GITHUB_REF_NAME"] = ref_name
        err = io.StringIO()
        code = pack.main(["--out", str(out_dir)], root=self.repo, environ=env, stderr=err)
        return code, err.getvalue(), out_dir

    def entries(self, ref_name: str | None = None) -> list[str]:
        """Build successfully and return the zip entry names in archive order."""
        code, err, out_dir = self.build(ref_name)
        self.assertEqual(code, 0, err)
        with zipfile.ZipFile(out_dir / "FS25_FAE.zip") as archive:
            return archive.namelist()

    def assert_refused(self, expected: str, ref_name: str | None = None) -> None:
        """Assert the build exits 2 with expected in its one error line and creates no --out."""
        code, err, out_dir = self.build(ref_name)
        self.assertEqual(code, 2, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(expected, err)
        self.assertFalse(out_dir.exists())

    def test_zip_holds_mod_at_root_and_lua_with_fixed_metadata(self) -> None:
        """Positive: sorted entries, modDesc.xml at the root, fixed time, mode, system, deflate, no extras."""
        code, err, out_dir = self.build()
        self.assertEqual(code, 0, err)
        with zipfile.ZipFile(out_dir / "FS25_FAE.zip") as archive:
            self.assertEqual(archive.namelist(), ENTRY_NAMES)
            self.assertEqual(archive.read("modDesc.xml"), mod_desc().encode("utf-8"))
            self.assertEqual(archive.read("lua/fae/Main.lua"), b"return {}\n")
            self.assertEqual(archive.read("LICENSE.txt"), LICENSE_TEXT.encode("utf-8"))
            for info in archive.infolist():  # bound: four fixture entries
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.external_attr >> 16, 0o100644)
                self.assertEqual(info.create_system, 3)
                self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED)
                self.assertEqual(info.extra, b"")

    def test_two_builds_are_byte_equal_and_listed_in_checksums(self) -> None:
        """Positive: one commit gives equal zip bytes and a SHA256SUMS line matching them."""
        first_code, first_err, first = self.build()
        os.utime(self.repo / "mod" / "icon.dds", (0, 0))
        second_code, second_err, second = self.build()
        self.assertEqual((first_code, second_code), (0, 0), first_err + second_err)
        data = (first / "FS25_FAE.zip").read_bytes()
        self.assertEqual(data, (second / "FS25_FAE.zip").read_bytes())
        line = f"{hashlib.sha256(data).hexdigest()}  FS25_FAE.zip\n"
        self.assertIn(line, (first / "SHA256SUMS").read_text(encoding="utf-8"))

    def test_zip_reads_the_commit_and_skips_ignored_and_other_lua_files(self) -> None:
        """Positive: ignored working files and non-Lua files under lua/fae stay out of the zip."""
        self.write(".gitignore", "*.bak\n")
        self.write("lua/fae/notes.txt", "notes\n")
        self.write("lua/other.lua", "return {}\n")
        self.commit()
        self.write("mod/stray.bak", "working file only\n")
        self.assertEqual(self.entries(), ENTRY_NAMES)

    def test_missing_mod_desc_refused(self) -> None:
        """Negative: a tree without mod/modDesc.xml is refused."""
        (self.repo / "mod" / "modDesc.xml").unlink()
        self.commit()
        self.assert_refused("no mod/modDesc.xml in the committed tree")

    @unittest.skipUnless(os.name == "posix", "creating a symlink needs extra rights elsewhere")
    def test_symlink_under_either_source_folder_refused(self) -> None:
        """Negative: a committed symlink under mod/ or lua/fae/ is refused."""
        for rel in ("mod/link.dds", "lua/fae/Link.lua"):  # bound: two source folders
            with self.subTest(rel=rel):
                os.symlink("elsewhere", self.repo / rel)
                self.commit()
                self.assert_refused(f"not a regular file: {rel!r}")
                (self.repo / rel).unlink()
                self.commit()

    def test_submodule_under_mod_refused(self) -> None:
        """Negative: a gitlink entry under mod/ is refused."""
        head = fixtures.run_git(self.repo, "rev-parse", "HEAD").stdout.strip()
        (self.repo / "mod" / "sub").mkdir()
        fixtures.run_git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{head},mod/sub")
        fixtures.run_git(self.repo, *fixtures.GIT_COMMIT_IDENTITY, "commit", "-qm", "gitlink")
        self.assert_refused("not a regular file: 'mod/sub'")

    def test_regular_file_in_place_of_a_source_folder_refused(self) -> None:
        """Negative: lua/fae committed as a regular file is refused."""
        (self.repo / "lua" / "fae" / "Main.lua").unlink()
        (self.repo / "lua" / "fae").rmdir()
        self.write("lua/fae", "not a folder\n")
        self.commit()
        self.assert_refused("not a regular file: 'lua/fae'")

    def test_two_sources_for_one_zip_path_refused(self) -> None:
        """Negative: mod/lua/fae/Main.lua and lua/fae/Main.lua collide."""
        self.write("mod/lua/fae/Main.lua", "return 1\n")
        self.commit()
        self.assert_refused("two sources for one mod zip path: 'lua/fae/Main.lua'")

    def test_missing_licence_refused(self) -> None:
        """Negative: a tree without the committed licence text is refused."""
        (self.repo / LICENSE_SOURCE).unlink()
        self.commit()
        self.assert_refused(f"no {LICENSE_SOURCE} in the committed tree")

    @unittest.skipUnless(os.name == "posix", "creating a symlink needs extra rights elsewhere")
    def test_symlink_as_licence_refused(self) -> None:
        """Negative: the licence committed as a symlink is refused."""
        (self.repo / LICENSE_SOURCE).unlink()
        os.symlink("elsewhere", self.repo / LICENSE_SOURCE)
        self.commit()
        self.assert_refused(f"not a regular file: {LICENSE_SOURCE!r}")

    def test_mod_licence_file_collides_with_the_licence_refused(self) -> None:
        """Negative: mod/LICENSE.txt and the licence text collide."""
        self.write("mod/LICENSE.txt", "other\n")
        self.commit()
        self.assert_refused("two sources for one mod zip path: 'LICENSE.txt'")

    def test_entry_limit_boundary(self) -> None:
        """Boundary: 512 entries pack; 513 entries are refused."""
        self.assertEqual(mod_zip.MAX_ENTRIES, 512)
        for index in range(mod_zip.MAX_ENTRIES - len(ENTRY_NAMES)):  # bound: MAX_ENTRIES
            self.write(f"mod/extra/{index}.txt", "x")
        self.commit()
        self.assertEqual(len(self.entries()), 512)
        self.write("mod/extra/over.txt", "x")
        self.commit()
        self.assert_refused("exceeds 512 entries")

    def test_total_byte_limit_boundary(self) -> None:
        """Boundary: content of exactly the byte limit packs; one byte less of limit refuses."""
        self.assertEqual(mod_zip.MAX_TOTAL_BYTES, 64 * 1024 * 1024)
        total = len(mod_desc().encode("utf-8")) + len("icon\n") + len("return {}\n") + len(LICENSE_TEXT)
        with mock.patch.object(mod_zip, "MAX_TOTAL_BYTES", total):
            self.assertEqual(self.entries(), ENTRY_NAMES)
        with mock.patch.object(mod_zip, "MAX_TOTAL_BYTES", total - 1):
            self.assert_refused(f"content exceeds {total - 1} bytes")

    def test_unheld_source_file_or_icon_name_refused(self) -> None:
        """Negative: a sourceFile or iconFilename naming a file outside the zip is refused."""
        cases = (
            (mod_desc(sources=SOURCE_LINE + '<sourceFile filename="lua/fae/Gone.lua"/>'), "'lua/fae/Gone.lua'"),
            (mod_desc(sources=SOURCE_LINE + "<sourceFile/>"), "''"),
            (mod_desc(icon="<iconFilename>gone.dds</iconFilename>"), "'gone.dds'"),
        )
        for document, name in cases:  # bound: three documents
            with self.subTest(name=name):
                self.write("mod/modDesc.xml", document)
                self.commit()
                self.assert_refused(f"names a file the mod zip does not hold: {name}")

    def test_lua_file_without_source_file_refused(self) -> None:
        """Negative: a .lua file under lua/fae, direct or nested, that no sourceFile names is refused."""
        for rel in ("lua/fae/Extra.lua", "lua/fae/deep/Nested.lua"):  # bound: two paths
            with self.subTest(rel=rel):
                self.write(rel, "return {}\n")
                self.commit()
                self.assert_refused(f"names {rel!r}")
                (self.repo / rel).unlink()
                self.commit()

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
                self.assert_refused("needs one version of four numeric parts")

    def test_tag_build_compares_the_first_three_parts(self) -> None:
        """Positive and negative: suffixes after '-' or '+' are ignored; any other difference is refused."""
        matching = ("v1.2.3", "1.2.3", "v1.2.3-rc.1", "v1.2.3+build.7", "v1.2.3-rc.1+build.7")
        for ref_name in matching:  # bound: five tags
            with self.subTest(ref_name=ref_name):
                self.assertEqual(self.entries(ref_name), ENTRY_NAMES)
        refused = ("v1.2.4", "v1.2.4-rc.1", "v1.2", "v1.2.3.0", "v1.2.3rc1", "vv1.2.3")
        for ref_name in refused:  # bound: six tags
            with self.subTest(ref_name=ref_name):
                whole = ref_name.removeprefix("v")
                self.assert_refused(f"does not match tag version {whole!r}", ref_name)

    def test_write_failure_is_wrapped_and_leaves_nothing_behind(self) -> None:
        """Negative: an OSError while writing the zip exits 2 with one line and removes the staging folder."""

        def fail_midway(_files: dict[str, bytes], dest: Path) -> None:
            """Leave a partial zip in the staging folder, then fail."""
            dest.write_bytes(b"partial")
            raise OSError("injected zip write failure")

        with mock.patch.object(mod_zip, "_write_zip", side_effect=fail_midway):
            self.assert_refused("cannot build FS25_FAE.zip: injected zip write failure")
        self.assertEqual([entry.name for entry in self.base.iterdir()], ["repo"])

    def test_without_ref_name_the_version_is_not_compared(self) -> None:
        """Positive: an untagged build accepts any four-part version."""
        self.write("mod/modDesc.xml", mod_desc(version="<version>9.8.7.6</version>"))
        self.commit()
        self.assertEqual(self.entries(), ENTRY_NAMES)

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
                self.assert_refused(expected)

    def test_mod_desc_size_boundary(self) -> None:
        """Boundary: modDesc.xml of exactly 1 MiB packs; one byte more is refused."""
        self.assertEqual(mod_zip.MAX_XML_BYTES, 1024 * 1024)
        padding = mod_zip.MAX_XML_BYTES - len(mod_desc()) - len("<!---->")
        self.write("mod/modDesc.xml", mod_desc(head=f"<!--{'a' * padding}-->"))
        self.commit()
        self.assertEqual(self.entries(), ENTRY_NAMES)
        self.write("mod/modDesc.xml", mod_desc(head=f"<!--{'a' * (padding + 1)}-->"))
        self.commit()
        self.assert_refused("modDesc.xml exceeds 1048576 bytes")


if __name__ == "__main__":
    unittest.main()

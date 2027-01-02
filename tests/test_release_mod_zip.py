# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Positive, negative, and boundary tests for tools/release_pack/mod_zip.py through pack.py.

Each case commits a small mod/ and lua/bullshift tree into a throwaway Git repository (the
isolated environment of test_release_pack.py) and runs pack.main on it. Refusal cases
assert exit status 2, the refusal text and that no --out directory was created. The checks on the content of
modDesc.xml are in test_release_mod_desc.py, which reuses the RepoFixture of this module.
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

SOURCE_LINE = '<sourceFile filename="lua/bullshift/Main.lua"/>'
ICON_LINE = "<iconFilename>icon.dds</iconFilename>"
ENTRY_NAMES = ["LICENSE.txt", "icon.dds", "lua/bullshift/Main.lua", "modDesc.xml"]
LICENSE_SOURCE = "LICENSES/EUPL-1.2.txt"
LICENSE_TEXT = "licence text\n"


def mod_desc(
    version: str = "<version>1.2.3.0</version>", icon: str = ICON_LINE, sources: str = SOURCE_LINE, head: str = "",
) -> str:
    """Return a modDesc.xml document assembled from the given fragments."""
    return f"{head}<modDesc>{version}{icon}<extraSourceFiles>{sources}</extraSourceFiles></modDesc>\n"


class RepoFixture(unittest.TestCase):
    """A throwaway repository with a minimal mod and the helpers that pack it; holds no test."""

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
        self.write("lua/bullshift/Main.lua", "return {}\n")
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
        with zipfile.ZipFile(out_dir / "FS25_BullShift.zip") as archive:
            return archive.namelist()

    def assert_refused(self, expected: str, ref_name: str | None = None) -> None:
        """Assert the build exits 2 with expected in its one error line and creates no --out."""
        code, err, out_dir = self.build(ref_name)
        self.assertEqual(code, 2, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(expected, err)
        self.assertFalse(out_dir.exists())


@unittest.skipIf(fixtures.GIT is None, "git is required on PATH to test tools/release_pack/mod_zip.py")
class ModZipTests(RepoFixture):
    """Verify the mod zip content, byte equality, limits and each refusal."""

    def test_zip_holds_mod_at_root_and_lua_with_fixed_metadata(self) -> None:
        """Positive: sorted entries, modDesc.xml at the root, fixed time, mode, system, deflate, no extras."""
        code, err, out_dir = self.build()
        self.assertEqual(code, 0, err)
        with zipfile.ZipFile(out_dir / "FS25_BullShift.zip") as archive:
            self.assertEqual(archive.namelist(), ENTRY_NAMES)
            self.assertEqual(archive.read("modDesc.xml"), mod_desc().encode("utf-8"))
            self.assertEqual(archive.read("lua/bullshift/Main.lua"), b"return {}\n")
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
        data = (first / "FS25_BullShift.zip").read_bytes()
        self.assertEqual(data, (second / "FS25_BullShift.zip").read_bytes())
        line = f"{hashlib.sha256(data).hexdigest()}  FS25_BullShift.zip\n"
        self.assertIn(line, (first / "SHA256SUMS").read_text(encoding="utf-8"))

    def test_zip_reads_the_commit_and_skips_ignored_and_other_lua_files(self) -> None:
        """Positive: ignored working files and non-Lua files under lua/bullshift stay out of the zip."""
        self.write(".gitignore", "*.bak\n")
        self.write("lua/bullshift/notes.txt", "notes\n")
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
        """Negative: a committed symlink under mod/ or lua/bullshift/ is refused."""
        for rel in ("mod/link.dds", "lua/bullshift/Link.lua"):  # bound: two source folders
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
        """Negative: lua/bullshift committed as a regular file is refused."""
        (self.repo / "lua" / "bullshift" / "Main.lua").unlink()
        (self.repo / "lua" / "bullshift").rmdir()
        self.write("lua/bullshift", "not a folder\n")
        self.commit()
        self.assert_refused("not a regular file: 'lua/bullshift'")

    def test_two_sources_for_one_zip_path_refused(self) -> None:
        """Negative: mod/lua/bullshift/Main.lua and lua/bullshift/Main.lua collide."""
        self.write("mod/lua/bullshift/Main.lua", "return 1\n")
        self.commit()
        self.assert_refused("two sources for one mod zip path: 'lua/bullshift/Main.lua'")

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

    def test_nested_lua_script_refused(self) -> None:
        """Negative: a .lua file in a folder below lua/bullshift is refused, also when a sourceFile names it."""
        rel = "lua/bullshift/deep/Nested.lua"
        self.write(rel, "return {}\n")
        for sources in (SOURCE_LINE, SOURCE_LINE + f'<sourceFile filename="{rel}"/>'):  # bound: two documents
            with self.subTest(sources=sources):
                self.write("mod/modDesc.xml", mod_desc(sources=sources))
                self.commit()
                self.assert_refused(f"would drop the nested script {rel!r}")

    def test_write_failure_is_wrapped_and_leaves_nothing_behind(self) -> None:
        """Negative: an OSError while writing the zip exits 2 with one line and removes the staging folder."""

        def fail_midway(_files: dict[str, bytes], dest: Path) -> None:
            """Leave a partial zip in the staging folder, then fail."""
            dest.write_bytes(b"partial")
            raise OSError("injected zip write failure")

        with mock.patch.object(mod_zip, "_write_zip", side_effect=fail_midway):
            self.assert_refused("cannot build FS25_BullShift.zip: injected zip write failure")
        self.assertEqual([entry.name for entry in self.base.iterdir()], ["repo"])


if __name__ == "__main__":
    unittest.main()

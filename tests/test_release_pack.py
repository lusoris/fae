# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Positive, negative, and boundary unit tests for tools/release_pack/pack.py.

Builds an isolated throwaway Git repository in a TemporaryDirectory with inherited
GIT_* overrides and GITHUB_REF_NAME stripped, GIT_CONFIG_GLOBAL set to os.devnull,
GIT_CONFIG_NOSYSTEM set to '1', and unsigned fixture commits (-c commit.gpgsign=false).
Verifies byte-identical tarball and SHA256SUMS output across repeated runs, gzip
mtime=0 headers, SHA256SUMS digest accuracy and sorting, archive member prefixing,
exit-2 single-line stderr refusals without creating dist on dirty trees, non-empty
output directories, or malformed versions, and 64/65-character and bare-'v' tag
boundaries.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

import tool_loader

pack = tool_loader.load_tool("tools/release_pack/pack.py")
ROOT = Path(__file__).resolve().parent.parent
PACK_SCRIPT = ROOT / "tools" / "release_pack" / "pack.py"
GIT = shutil.which("git")
SUBPROCESS_TIMEOUT_S = 30
MAX_MEMBERS = 64
CHECKSUM_LINE_RE = re.compile(r"([0-9a-f]{64})  ([^\r\n/]+)")
# Strip inherited GIT_* overrides, Python import overrides, and GITHUB_REF_NAME (at most len(os.environ) keys).
FIXTURE_ENV = {
    key: value
    for key, value in os.environ.items()
    if not key.startswith("GIT_")
    and key != "GITHUB_REF_NAME"
    and key not in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE")
}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
GIT_COMMIT_IDENTITY = (
    "-c", "user.name=Release Pack Fixture",
    "-c", "user.email=pack-fixture@example.invalid",
    "-c", "commit.gpgsign=false",
)
SAMPLE_MANIFEST = b'{\n  "files": [\n    {"path": "README.md", "bytes": 12}\n  ]\n}\n'


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one Git command inside the isolated fixture repository under SUBPROCESS_TIMEOUT_S."""
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env=FIXTURE_ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=SUBPROCESS_TIMEOUT_S,
        check=True,
    )


@unittest.skipIf(GIT is None, "git is required on PATH to test tools/release_pack/pack.py")
class ReleasePackTests(unittest.TestCase):
    """Verify deterministic archive packing, checksums, refusal paths, and version bounds."""

    def setUp(self) -> None:
        """Create a throwaway Git repository with committed files and handoff/MANIFEST.json."""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.base = Path(temp_dir.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        run_git(self.repo, "init", "-q", "--template=")
        (self.repo / "README.md").write_text("fae fixture\n", encoding="utf-8", newline="\n")
        (self.repo / "lua").mkdir()
        (self.repo / "lua" / "init.lua").write_text("return {}\n", encoding="utf-8", newline="\n")
        (self.repo / "handoff").mkdir()
        (self.repo / "handoff" / "MANIFEST.json").write_bytes(SAMPLE_MANIFEST)
        run_git(self.repo, "add", "--", ".")
        run_git(self.repo, *GIT_COMMIT_IDENTITY, "commit", "-qm", "Initial fixture commit")
        self.head = run_git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def run_pack_cli(
        self, out: str | Path, *, ref_name: str | None = None, extra_args: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess[str]:
        """Invoke pack.py in isolated Python mode (-I) inside self.repo with optional GITHUB_REF_NAME."""
        env = dict(FIXTURE_ENV)
        if ref_name is not None:
            env["GITHUB_REF_NAME"] = ref_name
        argv = [sys.executable, "-I", str(PACK_SCRIPT), "--out", str(out), *extra_args]
        return subprocess.run(
            argv,
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )

    def assert_refused(self, result: subprocess.CompletedProcess[str], out_dir: Path) -> None:
        """Assert exit status 2, empty stdout, one 'release-pack: ' stderr line, and no out_dir created."""
        self.assertEqual(result.returncode, 2, f"stdout={result.stdout!r} stderr={result.stderr!r}")
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.endswith("\n"), repr(result.stderr))
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("release-pack: "), lines[0])
        self.assertGreater(len(lines[0]), len("release-pack: "))
        self.assertFalse(out_dir.exists(), f"refused run created {out_dir}")

    def verify_archive_members(self, tarball_path: Path, expected_version: str) -> None:
        """Verify every archive member sits under fae-<expected_version>/ and matches committed bytes."""
        prefix_root = f"fae-{expected_version}"
        prefix_slash = f"{prefix_root}/"
        with tarfile.open(tarball_path, mode="r:gz") as archive:
            members = archive.getmembers()
            self.assertGreater(len(members), 0)
            self.assertLessEqual(len(members), MAX_MEMBERS)
            seen_files: dict[str, bytes] = {}
            # Inspect each archive member within MAX_MEMBERS.
            for member in members:
                if member.name == prefix_root:
                    self.assertTrue(member.isdir(), member.name)
                    continue
                self.assertTrue(member.name.startswith(prefix_slash), member.name)
                rel_parts = member.name[len(prefix_slash):].split("/")
                self.assertTrue(all(part not in ("", ".", "..") for part in rel_parts), member.name)
                if member.isfile():
                    extracted = archive.extractfile(member)
                    self.assertIsNotNone(extracted)
                    assert extracted is not None
                    with extracted:
                        seen_files[member.name[len(prefix_slash):]] = extracted.read()
        self.assertEqual(
            seen_files,
            {
                "README.md": b"fae fixture\n",
                "lua/init.lua": b"return {}\n",
                "handoff/MANIFEST.json": SAMPLE_MANIFEST,
            },
        )

    def verify_packed_dir(self, out_dir: Path, expected_version: str) -> tuple[bytes, bytes]:
        """Verify SHA256SUMS, handoff-MANIFEST.json, gzip mtime=0, and archive member prefixes."""
        tarball_name = f"fae-{expected_version}.tar.gz"
        expected_files = sorted(("SHA256SUMS", tarball_name, "handoff-MANIFEST.json"))
        actual_files = sorted(entry.name for entry in out_dir.iterdir())
        self.assertEqual(actual_files, expected_files)

        manifest_copy = (out_dir / "handoff-MANIFEST.json").read_bytes()
        self.assertEqual(manifest_copy, SAMPLE_MANIFEST)

        tarball_bytes = (out_dir / tarball_name).read_bytes()
        self.assertGreaterEqual(len(tarball_bytes), 10)
        self.assertEqual(tarball_bytes[:2], b"\x1f\x8b")
        gzip_mtime = struct.unpack("<I", tarball_bytes[4:8])[0]
        self.assertEqual(gzip_mtime, 0)

        checksums_raw = (out_dir / "SHA256SUMS").read_bytes()
        checksums_text = checksums_raw.decode("utf-8")
        self.assertTrue(checksums_text.endswith("\n"))
        raw_lines = checksums_text.splitlines()
        self.assertEqual(len(raw_lines), 2)
        listed_names: list[str] = []
        # Check each of the two SHA256SUMS rows verified above.
        for line in raw_lines:
            match = CHECKSUM_LINE_RE.fullmatch(line)
            self.assertIsNotNone(match, f"malformed SHA256SUMS line: {line!r}")
            assert match is not None
            digest, filename = match.groups()
            listed_names.append(filename)
            actual_digest = hashlib.sha256((out_dir / filename).read_bytes()).hexdigest()
            self.assertEqual(digest, actual_digest, filename)
        self.assertEqual(listed_names, sorted((tarball_name, "handoff-MANIFEST.json")))
        self.verify_archive_members(out_dir / tarball_name, expected_version)
        return tarball_bytes, checksums_raw

    def test_two_runs_on_same_commit_produce_identical_tarball_and_checksums(self) -> None:
        """Positive: two runs on one commit produce byte-identical tarball and SHA256SUMS."""
        out_first = self.base / "dist-first"
        out_second = self.base / "dist-second"
        first = self.run_pack_cli(out_first)
        second = self.run_pack_cli(out_second)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, "")
        self.assertEqual(first.stderr, "")
        expected_version = self.head[:12]
        tar_first, sums_first = self.verify_packed_dir(out_first, expected_version)
        tar_second, sums_second = self.verify_packed_dir(out_second, expected_version)
        self.assertEqual(tar_first, tar_second)
        self.assertEqual(sums_first, sums_second)

    def test_tag_ref_strips_one_leading_v_and_accepts_empty_existing_out_dir(self) -> None:
        """Positive: GITHUB_REF_NAME strips one leading 'v' and packs into an existing empty directory."""
        out_plain = self.base / "dist-plain"
        plain = self.run_pack_cli(out_plain, ref_name="2.0.0")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.verify_packed_dir(out_plain, "2.0.0")

        out_double_v = self.base / "dist-double-v"
        double_v = self.run_pack_cli(out_double_v, ref_name="vv0.3.0")
        self.assertEqual(double_v.returncode, 0, double_v.stderr)
        self.verify_packed_dir(out_double_v, "v0.3.0")

        out_tagged = self.repo / "dist"
        out_tagged.mkdir()
        tagged = self.run_pack_cli("dist", ref_name="v1.4.0-rc.1+build.7")
        self.assertEqual(tagged.returncode, 0, tagged.stderr)
        self.verify_packed_dir(out_tagged, "1.4.0-rc.1+build.7")

    def test_dirty_working_tree_refused_without_writing_dist(self) -> None:
        """Negative: unstaged, staged, and untracked changes each exit 2 and write no dist directory."""
        readme = self.repo / "README.md"
        original = readme.read_text(encoding="utf-8")

        readme.write_text("modified\n", encoding="utf-8", newline="\n")
        self.assert_refused(self.run_pack_cli("dist-unstaged"), self.repo / "dist-unstaged")

        run_git(self.repo, "add", "--", "README.md")
        self.assert_refused(self.run_pack_cli("dist-staged"), self.repo / "dist-staged")

        readme.write_text(original, encoding="utf-8", newline="\n")
        run_git(self.repo, "add", "--", "README.md")
        untracked = self.repo / "notes.txt"
        untracked.write_text("scratch\n", encoding="utf-8", newline="\n")
        self.assert_refused(self.run_pack_cli("dist-untracked"), self.repo / "dist-untracked")

    def test_non_empty_or_non_directory_out_refused(self) -> None:
        """Negative: a non-empty --out directory or file --out exits 2 and leaves existing contents intact."""
        non_empty = self.base / "non-empty-dist"
        non_empty.mkdir()
        marker = non_empty / "keep.txt"
        marker.write_text("existing\n", encoding="utf-8", newline="\n")
        result = self.run_pack_cli(non_empty)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("release-pack: "), lines[0])
        self.assertEqual([entry.name for entry in non_empty.iterdir()], ["keep.txt"])
        self.assertEqual(marker.read_text(encoding="utf-8"), "existing\n")

        file_out = self.base / "file-out"
        file_out.write_text("not a dir\n", encoding="utf-8", newline="\n")
        file_result = self.run_pack_cli(file_out)
        self.assertEqual(file_result.returncode, 2)
        self.assertEqual(len(file_result.stderr.splitlines()), 1)
        self.assertTrue(file_result.stderr.startswith("release-pack: "))
        self.assertEqual(file_out.read_text(encoding="utf-8"), "not a dir\n")

    def test_bad_versions_refused_without_writing_dist(self) -> None:
        """Negative: empty, punctuation-leading, or disallowed-character versions exit 2 and write no dist."""
        bad_refs = (
            "",
            "-1.0.0",
            "v-1.0.0",
            ".1.0.0",
            "+1.0.0",
            "v1.0.0/branch",
            "v1.0_0",
            "v1.0 0",
            "v1.0.0\n",
        )
        # Check each of the nine malformed tag references above.
        for index, bad_ref in enumerate(bad_refs):
            out_dir = self.repo / f"dist-bad-{index}"
            with self.subTest(ref_name=bad_ref):
                self.assert_refused(self.run_pack_cli(out_dir, ref_name=bad_ref), out_dir)

    def test_version_length_and_bare_v_boundaries(self) -> None:
        """Boundary: 1-char and 64-char versions pass; bare 'v' and 65-char versions exit 2 with no dist."""
        bare_v_out = self.repo / "dist-bare-v"
        self.assert_refused(self.run_pack_cli(bare_v_out, ref_name="v"), bare_v_out)

        one_char_out = self.base / "dist-1char"
        one_char = self.run_pack_cli(one_char_out, ref_name="v0")
        self.assertEqual(one_char.returncode, 0, one_char.stderr)
        self.verify_packed_dir(one_char_out, "0")

        version_64 = "1" + "a" * 63
        self.assertEqual(len(version_64), 64)
        out_64_plain = self.base / "dist-64-plain"
        res_64_plain = self.run_pack_cli(out_64_plain, ref_name=version_64)
        self.assertEqual(res_64_plain.returncode, 0, res_64_plain.stderr)
        self.verify_packed_dir(out_64_plain, version_64)

        out_64_tagged = self.base / "dist-64-tagged"
        res_64_tagged = self.run_pack_cli(out_64_tagged, ref_name="v" + version_64)
        self.assertEqual(res_64_tagged.returncode, 0, res_64_tagged.stderr)
        self.verify_packed_dir(out_64_tagged, version_64)

        version_65 = "1" + "a" * 64
        self.assertEqual(len(version_65), 65)
        out_65_plain = self.repo / "dist-65-plain"
        self.assert_refused(self.run_pack_cli(out_65_plain, ref_name=version_65), out_65_plain)

        out_65_tagged = self.repo / "dist-65-tagged"
        self.assert_refused(self.run_pack_cli(out_65_tagged, ref_name="v" + version_65), out_65_tagged)

    def test_missing_manifest_and_missing_out_flag_refused(self) -> None:
        """Negative: missing handoff/MANIFEST.json or missing --out CLI flag exits 2 with 'release-pack: '."""
        cli_missing = subprocess.run(
            [sys.executable, "-I", str(PACK_SCRIPT)],
            cwd=self.repo,
            env=FIXTURE_ENV,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        self.assertEqual(cli_missing.returncode, 2)
        self.assertEqual(len(cli_missing.stderr.splitlines()), 1)
        self.assertTrue(cli_missing.stderr.startswith("release-pack: "))

        run_git(self.repo, "rm", "-q", "--", "handoff/MANIFEST.json")
        run_git(self.repo, *GIT_COMMIT_IDENTITY, "commit", "-qm", "Remove manifest")
        out_no_manifest = self.repo / "dist-no-manifest"
        self.assert_refused(self.run_pack_cli(out_no_manifest), out_no_manifest)

    def test_helper_isolation_arg_bounds_and_error_formatting(self) -> None:
        """Unit: isolated_git_env strips GIT_* overrides, parse_out_arg bounds argv, errors stay one line."""
        isolated = pack.isolated_git_env(
            {
                "PATH": "/usr/bin",
                "GIT_DIR": "/unwanted/git-dir",
                "GIT_WORK_TREE": "/unwanted/tree",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
            }
        )
        self.assertEqual(
            isolated,
            {"PATH": "/usr/bin", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        )
        self.assertEqual(pack.format_error_line("first\nsecond"), "release-pack: first second\n")
        with self.assertRaises(pack.PackError):
            pack.parse_out_arg(["--out", "   "])
        with self.assertRaises(pack.PackError):
            pack.parse_out_arg(["--out", "dist", *(["--extra"] * pack.MAX_ARGV)])


if __name__ == "__main__":
    unittest.main()

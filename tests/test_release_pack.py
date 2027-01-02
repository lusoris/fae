# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Positive, negative, and boundary unit tests for tools/release_pack/pack.py.

Builds an isolated throwaway Git repository in a TemporaryDirectory with inherited
GIT_* overrides and GITHUB_REF_NAME stripped, GIT_CONFIG_GLOBAL set to os.devnull,
GIT_CONFIG_NOSYSTEM set to '1', and unsigned fixture commits (-c commit.gpgsign=false).
Verifies equal tarball and SHA256SUMS bytes across repeated runs on the same commit
with the same zlib build (with no byte-equality claim across runner images and per-build
SHA256SUMS digests computed from each build's output bytes), local tar.umask override
invariance, gzip mtime=0 headers, SHA256SUMS sorting, archive member prefixing,
streaming git archive byte-cap refusal and process stop without creating --out,
sibling staging directory cleanup and retry after an injected hashing failure,
dirty-tree refusals (including status.showUntrackedFiles=no with an untracked file),
non-empty or non-directory --out refusals, 64/65-character and bare-'v' tag boundaries,
enforced Git config isolation barriers, and MAX_ARGV bounds with syntactically valid
arguments. The fixture carries a minimal mod/ and lua/bullshift tree with modDesc version 1.2.3.0
for FS25_BullShift.zip, so tag runs that also pass mod_desc.py use 1.2.3 with an optional suffix. pack.py
packs other valid tag names too; mod_desc.py refuses those zips by its version comparison, and
their VERSION is checked through resolve_version.
"""

from __future__ import annotations

import hashlib
import io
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
from unittest import mock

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
MOD_FIXTURE = {
    "mod/modDesc.xml": (
        b'<modDesc><version>1.2.3.0</version><extraSourceFiles>'
        b'<sourceFile filename="lua/bullshift/Main.lua"/></extraSourceFiles></modDesc>\n'
    ),
    "lua/bullshift/Main.lua": b"return {}\n",
    "LICENSES/EUPL-1.2.txt": b"licence text\n",
}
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


class _TrackedTemp:
    """Delegate to a TemporaryFile while counting bytes written and final on-disk size."""

    def __init__(
        self, inner: object, written_totals: list[int], disk_sizes: list[int], track: bool,
    ) -> None:
        """Wrap inner TemporaryFile and record writes and st_size when track is True."""
        self._inner = inner
        self._written_totals = written_totals
        self._disk_sizes = disk_sizes
        self._track = track

    def __enter__(self) -> _TrackedTemp:
        """Enter the underlying TemporaryFile context."""
        self._inner.__enter__()  # type: ignore[attr-defined]
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool | None:
        """Record on-disk byte size before closing and exit the TemporaryFile context."""
        if self._track:
            self._inner.flush()  # type: ignore[attr-defined]
            self._disk_sizes.append(os.fstat(self._inner.fileno()).st_size)  # type: ignore[attr-defined]
        return self._inner.__exit__(exc_type, exc, tb)  # type: ignore[attr-defined]

    def write(self, data: bytes) -> int:
        """Record byte count written to the tar temporary file and forward to inner."""
        if self._track:
            self._written_totals[0] += len(data)
        return self._inner.write(data)  # type: ignore[attr-defined]

    def __getattr__(self, name: str) -> object:
        """Forward remaining file attributes to the underlying TemporaryFile."""
        return getattr(self._inner, name)


def _wrap_popen_spy(
    real_popen: object, kill_calls: list[int], wait_timeouts: list[float | None],
) -> object:
    """Return a Popen wrapper that launches real child processes and records kill and wait calls."""

    def tracked_popen(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        """Launch real child process via Popen and attach kill and wait spies."""
        proc = real_popen(*args, **kwargs)  # type: ignore[operator]
        real_kill = proc.kill
        real_wait = proc.wait

        def spy_kill() -> None:
            """Record kill invocation and forward to Popen.kill."""
            kill_calls.append(1)
            real_kill()

        def spy_wait(timeout: float | None = None) -> int:
            """Record wait timeout and forward to Popen.wait."""
            wait_timeouts.append(timeout)
            return real_wait(timeout=timeout)

        proc.kill = spy_kill  # type: ignore[method-assign]
        proc.wait = spy_wait  # type: ignore[method-assign]
        return proc

    return tracked_popen


@unittest.skipIf(GIT is None, "git is required on PATH to test tools/release_pack/pack.py")
class ReleasePackTests(unittest.TestCase):
    """Verify same-zlib archive packing, per-build checksums, staging cleanup, refusal paths, and bounds."""

    def setUp(self) -> None:
        """Create a throwaway Git repository with committed files and handoff/MANIFEST.json."""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.base = Path(temp_dir.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        run_git(self.repo, "init", "-q", "--template=")
        (self.repo / "README.md").write_text("bullshift fixture\n", encoding="utf-8", newline="\n")
        (self.repo / "lua").mkdir()
        (self.repo / "lua" / "init.lua").write_text("return {}\n", encoding="utf-8", newline="\n")
        for rel, data in MOD_FIXTURE.items():  # bound: three fixture files
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_bytes(data)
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

    def assert_tag_mismatch(self, ref_name: str, version: str) -> None:
        """Assert ref_name resolves to version, pack.py packs it and mod_desc.py refuses the zip for its modDesc."""
        self.assertEqual(pack.resolve_version(self.head, {"GITHUB_REF_NAME": ref_name}), version)
        out_dir = self.base / f"dist-mismatch-{version}"
        packed = self.run_pack_cli(out_dir, ref_name=ref_name)
        self.assertEqual(packed.returncode, 0, packed.stderr)
        result = subprocess.run(
            [sys.executable, "-I", str(PACK_SCRIPT.parent / "mod_desc.py"), str(out_dir / "FS25_BullShift.zip")],
            env={**FIXTURE_ENV, "GITHUB_REF_NAME": ref_name},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        self.assertEqual(result.returncode, 2, f"stdout={result.stdout!r} stderr={result.stderr!r}")
        self.assertEqual(result.stdout, "")
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("release-pack: "), lines[0])
        self.assertIn(f"does not match tag version {version!r}", result.stderr)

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
        """Verify every archive member sits under bullshift-<expected_version>/ and matches committed bytes."""
        prefix_root = f"bullshift-{expected_version}"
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
                "README.md": b"bullshift fixture\n",
                "lua/init.lua": b"return {}\n",
                "handoff/MANIFEST.json": SAMPLE_MANIFEST,
                **MOD_FIXTURE,
            },
        )

    def verify_packed_dir(self, out_dir: Path, expected_version: str) -> tuple[bytes, bytes]:
        """Verify SHA256SUMS, handoff-MANIFEST.json, gzip mtime=0, and archive member prefixes."""
        tarball_name = f"bullshift-{expected_version}.tar.gz"
        expected_files = sorted(("SHA256SUMS", tarball_name, "handoff-MANIFEST.json", "FS25_BullShift.zip"))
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
        self.assertEqual(len(raw_lines), 3)
        listed_names: list[str] = []
        # Check each of the three SHA256SUMS rows verified above.
        for line in raw_lines:
            match = CHECKSUM_LINE_RE.fullmatch(line)
            self.assertIsNotNone(match, f"malformed SHA256SUMS line: {line!r}")
            assert match is not None
            digest, filename = match.groups()
            listed_names.append(filename)
            actual_digest = hashlib.sha256((out_dir / filename).read_bytes()).hexdigest()
            self.assertEqual(digest, actual_digest, filename)
        self.assertEqual(listed_names, sorted((tarball_name, "handoff-MANIFEST.json", "FS25_BullShift.zip")))
        self.verify_archive_members(out_dir / tarball_name, expected_version)
        return tarball_bytes, checksums_raw

    def test_two_runs_on_same_commit_produce_identical_tarball_and_checksums(self) -> None:
        """Positive: two runs on one commit with the same zlib build produce equal bytes and checksums."""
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
        plain = self.run_pack_cli(out_plain, ref_name="1.2.3")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.verify_packed_dir(out_plain, "1.2.3")

        self.assert_tag_mismatch("vv0.3.0", "v0.3.0")

        out_tagged = self.repo / "dist"
        out_tagged.mkdir()
        tagged = self.run_pack_cli("dist", ref_name="v1.2.3-rc.1+build.7")
        self.assertEqual(tagged.returncode, 0, tagged.stderr)
        self.verify_packed_dir(out_tagged, "1.2.3-rc.1+build.7")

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
                result = self.run_pack_cli(out_dir, ref_name=bad_ref)
                self.assert_refused(result, out_dir)
                self.assertIn("invalid version", result.stderr)

    def test_version_length_and_bare_v_boundaries(self) -> None:
        """Boundary: 1-char and 64-char versions are valid; bare 'v' and 65-char versions are not."""
        bare_v_out = self.repo / "dist-bare-v"
        self.assert_refused(self.run_pack_cli(bare_v_out, ref_name="v"), bare_v_out)

        self.assert_tag_mismatch("v0", "0")

        version_64 = "1.2.3-" + "a" * 58
        self.assertEqual(len(version_64), 64)
        out_64_plain = self.base / "dist-64-plain"
        res_64_plain = self.run_pack_cli(out_64_plain, ref_name=version_64)
        self.assertEqual(res_64_plain.returncode, 0, res_64_plain.stderr)
        self.verify_packed_dir(out_64_plain, version_64)

        out_64_tagged = self.base / "dist-64-tagged"
        res_64_tagged = self.run_pack_cli(out_64_tagged, ref_name="v" + version_64)
        self.assertEqual(res_64_tagged.returncode, 0, res_64_tagged.stderr)
        self.verify_packed_dir(out_64_tagged, version_64)

        version_65 = "1.2.3-" + "a" * 59
        self.assertEqual(len(version_65), 65)
        # Each of the two spellings must fail on length, not on the modDesc comparison.
        for index, ref_name in enumerate((version_65, "v" + version_65)):
            out_dir = self.repo / f"dist-65-{index}"
            result = self.run_pack_cli(out_dir, ref_name=ref_name)
            self.assert_refused(result, out_dir)
            self.assertIn("invalid version", result.stderr)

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

    def test_untracked_file_refused_when_show_untracked_files_is_no(self) -> None:
        """Negative: status.showUntrackedFiles=no in local config still refuses an untracked file."""
        run_git(self.repo, "config", "status.showUntrackedFiles", "no")
        (self.repo / "notes.txt").write_text("scratch\n", encoding="utf-8", newline="\n")
        out_dir = self.base / "dist-hidden-untracked"
        self.assert_refused(self.run_pack_cli(out_dir), out_dir)

    def test_local_tar_umask_config_yields_identical_bytes(self) -> None:
        """Positive: local tar.umask config does not alter archive bytes when packed with the same zlib build."""
        out_without = self.base / "dist-without-umask"
        first = self.run_pack_cli(out_without, ref_name="v1.2.3")
        self.assertEqual(first.returncode, 0, first.stderr)
        tar_without, sums_without = self.verify_packed_dir(out_without, "1.2.3")

        run_git(self.repo, "config", "tar.umask", "0077")
        out_with = self.base / "dist-with-umask"
        err_buf = io.StringIO()
        minimal_env = {
            key: value
            for key, value in FIXTURE_ENV.items()
            if key not in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
        }
        minimal_env["GITHUB_REF_NAME"] = "v1.2.3"
        code = pack.main(["--out", str(out_with)], root=self.repo, environ=minimal_env, stderr=err_buf)
        self.assertEqual(code, 0, err_buf.getvalue())
        tar_with, sums_with = self.verify_packed_dir(out_with, "1.2.3")
        self.assertEqual(tar_without, tar_with)
        self.assertEqual(sums_without, sums_with)

    def test_archive_byte_limit_stops_git_archive_without_creating_out(self) -> None:
        """Negative: exceeding MAX_ARCHIVE_BYTES kills and reaps git archive, writes <= limit, and creates no out."""
        out_parent = self.base / "cap-parent"
        out_parent.mkdir()
        out_dir = out_parent / "dist"
        real_temp_file = tempfile.TemporaryFile
        written_totals: list[int] = []
        disk_sizes: list[int] = []
        kill_calls: list[int] = []
        wait_timeouts: list[float | None] = []

        def open_tracked_temp(*args: object, **kwargs: object) -> _TrackedTemp:
            """Track bytes written to the first TemporaryFile (tar_tmp) opened by pack_release."""
            track = len(written_totals) == 0
            if track:
                written_totals.append(0)
            return _TrackedTemp(
                real_temp_file(*args, **kwargs), written_totals, disk_sizes, track,  # type: ignore[arg-type]
            )

        err_buf = io.StringIO()
        popen_spy = _wrap_popen_spy(subprocess.Popen, kill_calls, wait_timeouts)
        with (
            mock.patch.object(pack, "MAX_ARCHIVE_BYTES", 64),
            mock.patch.object(pack, "CHUNK_BYTES", 32),
            mock.patch.object(pack.tempfile, "TemporaryFile", side_effect=open_tracked_temp),
            mock.patch.object(pack.subprocess, "Popen", side_effect=popen_spy),
        ):
            code = pack.main(["--out", str(out_dir)], root=self.repo, environ=FIXTURE_ENV, stderr=err_buf)
        self.assertEqual(code, 2)
        err_lines = err_buf.getvalue().splitlines()
        self.assertEqual(len(err_lines), 1, err_lines)
        self.assertTrue(err_lines[0].startswith("release-pack: "), err_lines[0])
        self.assertIn("exceeds 64 bytes", err_lines[0])
        self.assertEqual(len(written_totals), 1)
        self.assertLessEqual(written_totals[0], 64)
        self.assertEqual(len(disk_sizes), 1)
        self.assertLessEqual(disk_sizes[0], 64)
        self.assertGreaterEqual(len(kill_calls), 1)
        self.assertTrue(any(timeout is not None and timeout > 0 for timeout in wait_timeouts), wait_timeouts)
        self.assertFalse(out_dir.exists())
        self.assertEqual(list(out_parent.iterdir()), [])

    def test_hashing_failure_cleans_staging_and_retry_succeeds(self) -> None:
        """Negative: an injected hashing failure removes staging, leaves no --out, and allows a clean retry."""
        out_parent = self.base / "stage-parent"
        out_parent.mkdir()
        out_dir = out_parent / "dist"
        created_staging: list[Path] = []
        real_mkdtemp = tempfile.mkdtemp

        def spy_mkdtemp(*args: object, **kwargs: object) -> str:
            """Record each staging directory created by tempfile.mkdtemp."""
            created = real_mkdtemp(*args, **kwargs)  # type: ignore[arg-type]
            created_staging.append(Path(created))
            return created

        fail_err = io.StringIO()
        with (
            mock.patch.object(pack.tempfile, "mkdtemp", side_effect=spy_mkdtemp),
            mock.patch.object(pack.pinlib, "sha256_file", side_effect=OSError("injected sha256 failure")),
        ):
            fail_code = pack.main(["--out", str(out_dir)], root=self.repo, environ=FIXTURE_ENV, stderr=fail_err)
        self.assertEqual(fail_code, 2)
        fail_lines = fail_err.getvalue().splitlines()
        self.assertEqual(len(fail_lines), 1, fail_lines)
        self.assertTrue(fail_lines[0].startswith("release-pack: "), fail_lines[0])
        self.assertEqual(len(created_staging), 1)
        self.assertEqual(created_staging[0].parent, out_parent)
        self.assertFalse(created_staging[0].exists())
        self.assertFalse(out_dir.exists())
        self.assertEqual(list(out_parent.iterdir()), [])

        retry_err = io.StringIO()
        retry_code = pack.main(["--out", str(out_dir)], root=self.repo, environ=FIXTURE_ENV, stderr=retry_err)
        self.assertEqual(retry_code, 0, retry_err.getvalue())
        self.assertEqual(retry_err.getvalue(), "")
        self.assertEqual([entry.name for entry in out_parent.iterdir()], ["dist"])
        self.verify_packed_dir(out_dir, self.head[:12])

    def test_helper_isolation_arg_bounds_and_error_formatting(self) -> None:
        """Unit: isolated_git_env enforces Git config barriers, parse_out_arg bounds valid argv, errors stay 1 line."""
        isolated = pack.isolated_git_env(
            {
                "PATH": "/usr/bin",
                "GIT_DIR": "/unwanted/git-dir",
                "GIT_WORK_TREE": "/unwanted/tree",
                "GIT_CONFIG_GLOBAL": "/unwanted/gitconfig",
                "GIT_CONFIG_NOSYSTEM": "0",
            }
        )
        self.assertEqual(
            isolated,
            {"PATH": "/usr/bin", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        )
        self.assertEqual(
            pack.isolated_git_env({"PATH": "/usr/bin"}),
            {"PATH": "/usr/bin", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        )
        self.assertEqual(pack.format_error_line("first\nsecond"), "release-pack: first second\n")
        with self.assertRaises(pack.PackError):
            pack.parse_out_arg(["--out", "   "])
        self.assertEqual(pack.parse_out_arg(["--out=dist"] * pack.MAX_ARGV), Path("dist"))
        with self.assertRaises(pack.PackError):
            pack.parse_out_arg(["--out=dist"] * (pack.MAX_ARGV + 1))


if __name__ == "__main__":
    unittest.main()

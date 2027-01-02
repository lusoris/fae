# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Offline replay tests for tools/release_install/install.sh using a local stub curl.

Verifies the shared release archive download, exact checksum-line check, sha256sum
verification, single-binary extraction, 0755 permissions, GITHUB_PATH append, and
exit-2 argument-count guard that moved out of .github/workflows/secrets.yml and
.github/workflows/trivy.yml. No network calls are made: a stub curl placed first
on PATH requires the pinned HTTPS and timeout flags and copies local tar.gz and
checksums fixtures built at test time with tarfile.
"""

from __future__ import annotations

import hashlib
import io
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
INSTALL_SCRIPT = ROOT / "tools" / "release_install" / "install.sh"
BASE_URL = "https://releases.example.invalid/download/v1.0.0"
ARCHIVE_NAME = "demo_1.0.0_linux_x64.tar.gz"
CHECKSUMS_NAME = "demo_1.0.0_checksums.txt"
BINARY_NAME = "demo-tool"
MAX_MEMBERS = 16
SUBPROCESS_TIMEOUT_S = 30
REQUIRED_TOOLS = ("bash", "grep", "mktemp", "sha256sum", "tar")
requires_posix_shebang = unittest.skipUnless(
    os.name == "posix", "the release installer launches a shebang curl stub found on PATH",
)

STUB_CURL_SOURCE = """\
import os
import pathlib
import shutil
import sys

EXPECTED = [
    "--proto", "=https", "--tlsv1.2", "-fsSL",
    "--connect-timeout", "15", "--max-time", "120", "-o",
]
if sys.argv[1:-2] != EXPECTED:
    sys.stderr.write(f"unexpected curl flags: {sys.argv[1:-2]!r}\\n")
    raise SystemExit(99)
dest = pathlib.Path(sys.argv[-2])
url = sys.argv[-1]
prefix = os.environ["BULLSHIFT_STUB_BASE_URL"] + "/"
if not url.startswith(prefix):
    sys.stderr.write(f"unexpected url: {url!r}\\n")
    raise SystemExit(22)
name = url[len(prefix):]
if not name or "/" in name or name in (".", ".."):
    sys.stderr.write(f"invalid asset name: {name!r}\\n")
    raise SystemExit(22)
source = pathlib.Path(os.environ["BULLSHIFT_STUB_DOWNLOADS"]) / name
if not source.is_file():
    sys.stderr.write(f"missing fixture asset: {name!r}\\n")
    raise SystemExit(22)
with open(os.environ["BULLSHIFT_STUB_CURL_LOG"], "a", encoding="utf-8") as log:
    log.write(url + "\\n")
shutil.copyfile(source, dest)
"""


def build_archive(dest: pathlib.Path, members: dict[str, tuple[bytes, int]]) -> str:
    """Write a .tar.gz archive at dest from {name: (payload, mode)} and return its sha256 hex digest.

    Raises ValueError when members holds more than MAX_MEMBERS entries.
    """
    if len(members) > MAX_MEMBERS:
        raise ValueError(f"archive member count {len(members)} exceeds {MAX_MEMBERS}")
    with tarfile.open(dest, "w:gz") as archive:
        for name, (payload, mode) in members.items():  # bound: MAX_MEMBERS archive entries
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            info.mode = mode
            archive.addfile(info, io.BytesIO(payload))
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def write_stub_curl(stub_dir: pathlib.Path) -> None:
    """Write an executable stub curl in stub_dir that enforces EXPECTED flags, logs URLs and copies local assets."""
    stub = stub_dir / "curl"
    stub.write_text(f"#!{sys.executable} -I\n" + STUB_CURL_SOURCE, encoding="utf-8")
    stub.chmod(0o755)


class ReleaseInstallTests(unittest.TestCase):
    """Positive, negative and boundary replay cases for tools/release_install/install.sh."""

    def setUp(self) -> None:
        """Require installer tools on PATH and prepare isolated stub, download, and output paths."""
        for tool in REQUIRED_TOOLS:  # bound: five required host utilities
            if shutil.which(tool) is None:
                self.skipTest(f"{tool} is required on PATH to run install.sh")
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        base = pathlib.Path(temp_dir.name)
        self.stub_dir = base / "stub-bin"
        self.stub_dir.mkdir()
        write_stub_curl(self.stub_dir)
        self.downloads = base / "downloads"
        self.downloads.mkdir()
        self.runner_temp = base / "runner-temp"
        self.runner_temp.mkdir()
        self.github_path = base / "github_path"
        self.github_path.write_text("", encoding="utf-8")
        self.curl_log = base / "curl.log"
        self.curl_log.write_text("", encoding="utf-8")

    def run_install(self, args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        """Execute install.sh with stub_dir prepended to PATH and isolated RUNNER_TEMP and GITHUB_PATH."""
        env = {
            "PATH": f"{self.stub_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "RUNNER_TEMP": str(self.runner_temp),
            "GITHUB_PATH": str(self.github_path),
            "BULLSHIFT_STUB_DOWNLOADS": str(self.downloads),
            "BULLSHIFT_STUB_BASE_URL": BASE_URL,
            "BULLSHIFT_STUB_CURL_LOG": str(self.curl_log),
            "LC_ALL": "C",
        }
        return subprocess.run(
            ["bash", str(INSTALL_SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )

    def default_args(self, digest: str) -> tuple[str, ...]:
        """Return the five positional arguments for installing BINARY_NAME with digest."""
        return (BINARY_NAME, BASE_URL, ARCHIVE_NAME, CHECKSUMS_NAME, digest)

    @requires_posix_shebang
    def test_valid_release_installs_executable_and_appends_github_path(self) -> None:
        """A matching checksum line and archive digest install the 0755 binary and append its bin folder."""
        payload = b"#!/bin/sh\necho demo-tool 1.0.0\n"
        digest = build_archive(self.downloads / ARCHIVE_NAME, {BINARY_NAME: (payload, 0o644)})
        (self.downloads / CHECKSUMS_NAME).write_text(
            f"{'f' * 64}  other_archive.tar.gz\n{digest}  {ARCHIVE_NAME}\n",
            encoding="utf-8",
        )
        self.github_path.write_text("/already/on/path\n", encoding="utf-8")
        result = self.run_install(self.default_args(digest))
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.github_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[0], "/already/on/path")
        bin_dir = pathlib.Path(lines[1])
        self.assertTrue(bin_dir.is_relative_to(self.runner_temp))
        self.assertEqual(bin_dir.name, "bin")
        self.assertEqual([entry.name for entry in bin_dir.iterdir()], [BINARY_NAME])
        installed = bin_dir / BINARY_NAME
        self.assertEqual(stat.S_IMODE(installed.lstat().st_mode), 0o755)
        version = subprocess.run(
            [str(installed)], capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_S, check=True,
        )
        self.assertEqual(version.stdout, "demo-tool 1.0.0\n")
        self.assertEqual(
            self.curl_log.read_text(encoding="utf-8").splitlines(),
            [f"{BASE_URL}/{ARCHIVE_NAME}", f"{BASE_URL}/{CHECKSUMS_NAME}"],
        )

    def assert_install_refused(self, digest: str) -> None:
        """Run install.sh with digest and assert a non-zero exit, empty GITHUB_PATH and no extracted binary."""
        result = self.run_install(self.default_args(digest))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.github_path.read_text(encoding="utf-8"), "")
        self.assertEqual(list(self.runner_temp.rglob(BINARY_NAME)), [])

    @requires_posix_shebang
    def test_missing_checksum_line_is_refused(self) -> None:
        """Planted: a checksums file lacking the expected archive line fails without publishing a bin path."""
        digest = build_archive(self.downloads / ARCHIVE_NAME, {BINARY_NAME: (b"#!/bin/sh\n", 0o755)})
        (self.downloads / CHECKSUMS_NAME).write_text(f"{'0' * 64}  {ARCHIVE_NAME}\n", encoding="utf-8")
        self.assert_install_refused(digest)

    @requires_posix_shebang
    def test_partial_checksum_line_is_refused(self) -> None:
        """Boundary: a prefix or suffix around '<sha256>  <archive>' fails even when the archive digest matches."""
        digest = build_archive(self.downloads / ARCHIVE_NAME, {BINARY_NAME: (b"#!/bin/sh\n", 0o755)})
        near_misses = (
            ("trailing_suffix", f"{digest}  {ARCHIVE_NAME}.sig\n"),
            ("leading_prefix", f"# {digest}  {ARCHIVE_NAME}\n"),
        )
        for label, line in near_misses:  # bound: two non-exact checksum lines
            with self.subTest(case=label):
                (self.downloads / CHECKSUMS_NAME).write_text(line, encoding="utf-8")
                self.assert_install_refused(digest)

    @requires_posix_shebang
    def test_changed_archive_bytes_are_refused(self) -> None:
        """Planted: a valid tar.gz whose bytes differ from the checksums digest fails sha256sum -c."""
        expected = build_archive(self.downloads / ARCHIVE_NAME, {BINARY_NAME: (b"#!/bin/sh\necho clean\n", 0o755)})
        (self.downloads / CHECKSUMS_NAME).write_text(f"{expected}  {ARCHIVE_NAME}\n", encoding="utf-8")
        tampered = build_archive(self.downloads / ARCHIVE_NAME, {BINARY_NAME: (b"#!/bin/sh\necho tampered\n", 0o755)})
        self.assertNotEqual(tampered, expected)
        self.assert_install_refused(expected)

    @requires_posix_shebang
    def test_extra_archive_member_is_not_extracted(self) -> None:
        """Planted: when the archive holds extra members, only the named binary is extracted into bin."""
        digest = build_archive(
            self.downloads / ARCHIVE_NAME,
            {
                BINARY_NAME: (b"#!/bin/sh\necho only-binary\n", 0o644),
                "LICENSE": (b"EUPL-1.2\n", 0o644),
                "helper": (b"#!/bin/sh\necho unwanted\n", 0o755),
            },
        )
        (self.downloads / CHECKSUMS_NAME).write_text(f"{digest}  {ARCHIVE_NAME}\n", encoding="utf-8")
        result = self.run_install(self.default_args(digest))
        self.assertEqual(result.returncode, 0, result.stderr)
        bin_dir = pathlib.Path(self.github_path.read_text(encoding="utf-8").strip())
        self.assertEqual([entry.name for entry in bin_dir.iterdir()], [BINARY_NAME])

    def test_wrong_argument_counts_exit_two(self) -> None:
        """Planted: zero, four and six arguments each fail immediately with exit status 2 and no downloads."""
        five = self.default_args("a" * 64)
        for bad_args in ((), five[:4], (*five, "extra")):  # bound: three wrong argument tuples
            with self.subTest(argc=len(bad_args)):
                result = self.run_install(bad_args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("usage:", result.stderr)
                self.assertEqual(self.curl_log.read_text(encoding="utf-8"), "")
                self.assertEqual(self.github_path.read_text(encoding="utf-8"), "")

    def test_build_archive_refuses_member_count_above_bound(self) -> None:
        """Boundary: build_archive refuses a member map larger than MAX_MEMBERS."""
        too_many = {f"m{idx}": (b"x", 0o644) for idx in range(MAX_MEMBERS + 1)}
        with self.assertRaises(ValueError):
            build_archive(self.downloads / ARCHIVE_NAME, too_many)


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check Trivy's scope and run the secret scanner against isolated Git fixtures."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tool_loader

scan = tool_loader.load_tool("tools/trivy_scan/scan.py")
# The comprehension visits len(os.environ) inherited variables.
FIXTURE_ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
TOKEN_PATHS = ("README.md", "tests/a.py", "examples/a.py", "vendor/a.py", "sub/vendor/a.py")
BINARY = bytes(range(32))


class TrivyScopeTests(unittest.TestCase):
    """Check coverage decisions and refusal of conflicting scanner options."""

    def test_secret_coverage_requires_ten_bytes(self):
        covered = "scanned.txt"
        small = "nine.txt"
        missing = "ten.txt"
        binary = "known.bin"
        sizes = {covered: 20, small: 9, missing: 10, binary: 64}
        self.assertEqual(scan.coverage_faults(set(sizes), sizes, {covered}, (binary,)), [missing])

    def test_stale_binary_exemptions(self):
        sizes = {"scanned.bin": 20}
        self.assertEqual(
            scan.coverage_faults(set(sizes), sizes, set(sizes), ("untracked.bin", "scanned.bin")),
            ["scanned.bin", "untracked.bin"],
        )

    def test_pip_lock_coverage(self):
        tracked = {"a/requirements.txt", "requirements-test.txt", "README.md"}
        self.assertEqual(scan.lock_faults(tracked, {"requirements-test.txt", "README.md"}), ["a/requirements.txt"])
        self.assertEqual(scan.lock_faults(tracked, tracked - {"README.md"}), [])
        extra = "nested/requirements-dev.txt"
        self.assertEqual(scan.lock_faults(tracked | {extra}, tracked | {extra}), [extra])

    def test_trivy_override_name_boundaries(self):
        self.assertEqual(scan.trivy_overrides({"PATH": "x"}), [])
        self.assertEqual(scan.trivy_overrides({"TRIVY": "x", "XTRIVY_A": "x"}), [])
        self.assertEqual(scan.trivy_overrides({"TRIVY_SKIP_FILES": "x", "TRIVY_": "y"}), ["TRIVY_", "TRIVY_SKIP_FILES"])

    def test_trivy_override_stops_before_scan_and_omits_value(self):
        overrides = {"TRIVY_SKIP_FILES": "omitted-value", "TRIVY_CACHE_DIR": "another-omitted-value"}
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": "dummy", **overrides}), contextlib.redirect_stdout(output):
            with mock.patch.object(scan, "scan_checkout") as checkout:
                self.assertEqual(scan.main(), 1)
        checkout.assert_not_called()
        self.assertIn("::error::remove inherited Trivy option TRIVY_SKIP_FILES", output.getvalue().splitlines())
        self.assertIn("::error::remove inherited Trivy option TRIVY_CACHE_DIR", output.getvalue().splitlines())
        self.assertNotIn("omitted-value", output.getvalue())

    def test_empty_cache_stops_before_scan(self):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": ""}), contextlib.redirect_stdout(output):
            with mock.patch.object(scan, "scan_checkout") as checkout:
                self.assertEqual(scan.main(), 1)
        checkout.assert_not_called()
        self.assertIn("::error::FAE_TRIVY_CACHE must name a cache directory", output.getvalue())

    def test_findings_must_agree_with_exit_status(self):
        finding = ("requirements-test.txt", "CVE-2019-10906", "HIGH")
        scan.validate_finding_status(0, [])
        scan.validate_finding_status(1, [finding])
        with self.assertRaisesRegex(ValueError, "exit status 1"):
            scan.validate_finding_status(1, [])
        with self.assertRaisesRegex(ValueError, "exit status 0"):
            scan.validate_finding_status(0, [finding])

    def test_coverage_findings_are_checked_even_when_the_real_scan_is_clean(self) -> None:
        """A clean findings report cannot cancel a HIGH or CRITICAL coverage secret."""
        cases = ((None, 0), ("MEDIUM", 0), ("HIGH", 1), ("CRITICAL", 1))
        # The four cases cover a canary alone and three severities.
        for severity, expected in cases:
            with self.subTest(severity=severity), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path = "source.txt"
                (root / path).write_text("a regular fixture\n", encoding="utf-8")
                secrets = [{"RuleID": "fae-coverage", "Severity": "CRITICAL"}]
                if severity:
                    secrets.append({"RuleID": "fixture-rule", "Severity": severity})
                reports = {"SchemaVersion": 2, "ArtifactName": ".", "ArtifactType": "filesystem"}
                coverage = dict(reports, Results=[{"Target": path, "Secrets": secrets}])
                runs = [
                    subprocess.CompletedProcess("trivy", 0, json.dumps(report).encode())
                    for report in (coverage, reports)
                ]
                output = io.StringIO()
                with mock.patch.object(scan, "tracked_paths", return_value={path}):
                    with mock.patch.object(scan, "BINARY_PATHS", ()):
                        with mock.patch.object(scan, "run_trivy", side_effect=runs) as runner:
                            with contextlib.redirect_stdout(output):
                                self.assertEqual(scan.scan_checkout(root, root, "secret", FIXTURE_ENV), expected)
                self.assertEqual(runner.call_count, 2)
                message = f"::error::{path}: fixture-rule ({severity})" if expected else (
                    "Trivy scope: 1 tracked paths, 1 coverage targets, 0 exempt paths"
                )
                self.assertEqual(output.getvalue().splitlines(), [message])

    def test_main_refuses_pythonpath_before_scanning(self) -> None:
        """An inherited Python import setting causes an error before Trivy starts."""
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"PYTHONPATH": "fixture-value", "FAE_TRIVY_CACHE": "unused"}):
            with mock.patch.object(scan, "run_trivy") as runner, contextlib.redirect_stdout(output):
                self.assertEqual(scan.main(), 1)
            runner.assert_not_called()
        self.assertEqual(output.getvalue(), "::error::remove inherited Python import setting PYTHONPATH\n")

    def test_trivy_children_receive_only_allow_listed_environment(self) -> None:
        """The coverage and findings subprocesses omit GIT_DIR and unrelated names."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stub = root / "trivy"
            stub.write_text(
                f"#!{sys.executable} -I\nimport json, os\nprint(json.dumps(sorted(os.environ)))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            runtime = {"PATH": temp, "HOME": temp, "LANG": "C", "LC_ALL": "C", "TMPDIR": temp, "NO_COLOR": "1"}
            expected = sorted([*runtime, "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"])
            with mock.patch.dict(os.environ, dict(runtime, GIT_DIR="unwanted", FAE_EXTRA="unwanted")):
                # The module runs one coverage scan and one findings scan.
                for coverage in (True, False):
                    with self.subTest(coverage=coverage):
                        run = scan.run_trivy(root, root, root / "config", "secret", coverage=coverage, git_env=FIXTURE_ENV)
                        self.assertEqual(run.returncode, 0, run.stderr)
                        self.assertEqual(json.loads(run.stdout), expected)


class TrivyLiveTests(unittest.TestCase):
    """Compare the protected secret scan with Trivy's defaults on planted inputs."""

    def setUp(self):
        if shutil.which("trivy") is None:
            message = "Trivy v0.76.2 is required on PATH for the live scope cases"
            if os.environ.get("FAE_REQUIRE_TRIVY") == "1":
                self.fail(message)
            self.skipTest(message)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        temp = Path(temp_dir.name)
        self.root = temp / "checkout"
        self.root.mkdir()
        self.cache = temp / "cache"
        self.cache.mkdir()

    def fixture_git(self, *args: str) -> bytes:
        """Run Git with the fixture's isolated configuration and return its output."""
        completed = subprocess.run(
            [
                "git", "-c", "user.name=Trivy Fixture", "-c", "user.email=trivy@example.invalid",
                "-c", "commit.gpgsign=false", *args,
            ],
            cwd=self.root, env=FIXTURE_ENV, capture_output=True, check=True, timeout=30,
        )
        return completed.stdout

    def stage(self, files: dict[str, bytes]):
        """Commit the requested files and a binary at the reviewed exemption path."""
        files = {"handoff/registries/research.sqlite3": BINARY, **files}
        # The fixture specifies len(files) paths, including the reviewed binary.
        for path, content in files.items():
            destination = self.root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
        commands = (["init", "-q", "--template="], ["add", "--", *files], ["commit", "-qm", "Plant Trivy fixture"])
        # Each fixture runs exactly three Git commands.
        for args in commands:
            self.fixture_git(*args)

    def module_run(self) -> tuple[int, list[str]]:
        """Run the module entry point with only the secret scanner enabled."""
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": str(self.cache)}), contextlib.redirect_stdout(output):
            status = scan.main(self.root, scanners="secret", git_env=FIXTURE_ENV)
        return status, output.getvalue().splitlines()

    def default_findings(self, *args: str) -> list[tuple[str, str, str]]:
        """Read finding metadata from Trivy without the module's configuration."""
        self.assertTrue(scan.trivy_environment_ok(os.environ))
        run = subprocess.run(
            [
                "trivy", "fs", "--scanners", "secret", "--format", "json", "--cache-dir", str(self.cache),
                "--skip-version-check", "--disable-telemetry", "--skip-db-update", "--skip-java-db-update", *args, ".",
            ],
            cwd=self.root, env=scan.tree.scanner_environment(FIXTURE_ENV),
            capture_output=True, check=False, timeout=120,
        )
        self.assertEqual(run.returncode, 0)
        return scan.report_findings(scan.report_results(run, coverage=True))

    def test_tracked_lfs_filter_is_refused_before_scan(self) -> None:
        """A tracked LFS filter produces one diagnostic per affected path before Trivy runs."""
        attributes = b"* filter=lfs\n"
        source = b"print('hello')\n"
        self.stage({".gitattributes": attributes, "source.py": source})
        self.assertEqual(self.fixture_git("show", ":.gitattributes"), attributes)
        self.assertEqual(self.fixture_git("show", ":source.py"), source)
        with mock.patch.object(scan, "run_trivy", wraps=scan.run_trivy) as run_trivy:
            status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, [
            "::error::.gitattributes: unsupported Git attribute filter: 'lfs'",
            "::error::handoff/registries/research.sqlite3: unsupported Git attribute filter: 'lfs'",
            "::error::source.py: unsupported Git attribute filter: 'lfs'",
        ])
        run_trivy.assert_not_called()

    def test_tracked_symlink_is_refused_before_scan(self) -> None:
        """A tracked symlink is refused with its index mode before Trivy runs."""
        self.stage({"target.py": b"print('hello')\n"})
        (self.root / "link.py").symlink_to("target.py")
        self.fixture_git("add", "--", "link.py")
        self.assertRegex(self.fixture_git("ls-files", "--stage", "--", "link.py"), rb"^120000 [0-9a-f]+ 0\tlink\.py\n$")
        with mock.patch.object(scan, "run_trivy", wraps=scan.run_trivy) as run_trivy:
            status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, ["::error::link.py: unsupported Git mode 120000"])
        run_trivy.assert_not_called()

    def test_tracked_text_eol_attribute_allows_scan(self) -> None:
        """Tracked text and LF attributes still allow Trivy to check coverage."""
        attributes = b"* text eol=lf\n"
        source = b"print('hello')\n"
        self.stage({".gitattributes": attributes, "source.py": source})
        self.assertEqual(self.fixture_git("show", ":.gitattributes"), attributes)
        self.assertEqual(self.fixture_git("show", ":source.py"), source)
        status, lines = self.module_run()
        self.assertEqual(status, 0, lines)
        self.assertEqual(lines, ["Trivy scope: 3 tracked paths, 2 coverage targets, 1 exempt paths"])

    def test_checkout_paths_skipped_by_trivy_are_refused(self):
        files = {
            "dev/a.py": b"ignored = True\n",
            "node_modules/a.py": b"ignored = True\n",
            "sub/node_modules/a.py": b"ignored = True\n",
            "fae-trivy-secret.yaml": b"ignored: true\n",
            "unlisted.bin": BINARY,
        }
        self.stage(files)
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(
            lines[:-1],
            [
                "::error::dev/a.py: missing secret coverage or stale binary exemption",
                "::error::fae-trivy-secret.yaml: missing secret coverage or stale binary exemption",
                "::error::node_modules/a.py: missing secret coverage or stale binary exemption",
                "::error::sub/node_modules/a.py: missing secret coverage or stale binary exemption",
                "::error::unlisted.bin: missing secret coverage or stale binary exemption",
            ],
        )

    def test_nested_dev_is_scanned_and_small_files_are_exempt(self):
        self.stage({"sub/dev/a.py": b"1234567890", "nine.txt": b"123456789"})
        status, lines = self.module_run()
        self.assertEqual(status, 0, lines)
        self.assertEqual(lines, ["Trivy scope: 3 tracked paths, 1 coverage targets, 2 exempt paths"])

    def test_default_allow_rules_hide_four_plants(self):
        # TOKEN_PATHS contains five paths, four suppressed by default Trivy allow rules.
        self.stage({path: planted_token() for path in TOKEN_PATHS})
        # Trivy's vendor allow rule matches /vendor/ within a relative path.
        self.assertEqual(self.default_findings("--secret-config", ""), [("vendor/a.py", "github-pat", "CRITICAL")])
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        # TOKEN_PATHS contains five paths with a planted secret each.
        self.assertEqual(lines, [f"::error::{path}: github-pat (CRITICAL)" for path in sorted(TOKEN_PATHS)])

    def test_checkout_configuration_does_not_hide_the_plant(self):
        self.stage({
            "settings.py": planted_token(),
            "trivy-secret.yaml": b"disable-rules: [github-pat]\n",
            "trivy.yaml": b"scan:\n  skip-files: [settings.py]\n",
            ".trivyignore": b"github-pat\n",
        })
        self.assertEqual(self.default_findings(), [])
        self.assertEqual(
            self.default_findings("--config", "", "--ignorefile", "", "--secret-config", ""),
            [("settings.py", "github-pat", "CRITICAL")],
        )
        status, lines = self.module_run()
        self.assertEqual(status, 1, lines)
        self.assertEqual(lines, ["::error::settings.py: github-pat (CRITICAL)"])


def planted_token() -> bytes:
    """Assemble a synthetic GitHub token in memory for the fixture."""
    return b"token = '" + b"gh" + b"p_" + b"k9Qm7Lp2F3Vx" + b"1yNb4R8t6JwS" + b"u0Gd5CzAaEoH" + b"'\n"

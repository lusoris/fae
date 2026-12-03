# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Replay checkout inputs that can narrow the required gitleaks history scan."""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_secret_scope as secret_scope
import tool_loader

MODULE_PATH = "tools/secret_scan/scan_history.py"
scan_history = tool_loader.load_tool(MODULE_PATH)
OLD_LOG_OPTS = "--log-opts=--full-history --all --diff-filter=uxdb --text -m"
ROUND_ONE_LOG_OPTS = "--log-opts=--full-history --all --diff-filter=tuxdb --text"
TIMEOUT_S = secret_scope.GITLEAKS_TIMEOUT_S


def leak_count_pattern(count: int) -> str:
    """Return a regex that matches the gitleaks leak count line for exactly the given count."""
    return rf"(?m)(?:\b|\x1b\[1m)leaks found: {count}(?:\x1b\[0m)?$"


class ScanHistoryTests(unittest.TestCase):
    def test_leak_count_pattern_matches_coloured_and_plain_exact_counts(self) -> None:
        """The leak count pattern matches coloured and plain lines and rejects other counts."""
        self.assertRegex("\x1b[33mWRN\x1b[0m \x1b[1mleaks found: 2\x1b[0m\n", leak_count_pattern(2))
        one_leak = leak_count_pattern(1)
        self.assertRegex("WRN leaks found: 1\n", one_leak)
        self.assertNotRegex("WRN leaks found: 12\n", one_leak)
        self.assertNotRegex("WRN leaks found: 2\n", one_leak)

    def test_find_first_exact_ignore_basename(self) -> None:
        """The ignore file lookup returns the first path whose basename is exactly .gitleaksignore."""
        self.assertEqual(scan_history.first_gitleaksignore([".gitleaksignore"]), ".gitleaksignore")
        paths = [".gitleaksignore.bak", "a/b/.gitleaksignore", ".gitleaksignore"]
        self.assertEqual(scan_history.first_gitleaksignore(paths), "a/b/.gitleaksignore")

    def test_ignore_name_lookalikes_are_allowed(self) -> None:
        """Names that only resemble .gitleaksignore, and an empty path list, are not refused."""
        paths = [".gitleaksignore.bak", "x.gitleaksignore", "gitleaksignore"]
        self.assertIsNone(scan_history.first_gitleaksignore(paths))
        self.assertIsNone(scan_history.first_gitleaksignore([]))

    def test_arguments_keep_text_and_all_refs_and_ignore_inline_allows(self) -> None:
        """The gitleaks arguments scan all local refs as text, ignore inline allows and use the given config."""
        args = scan_history.gitleaks_args("gitleaks", ".gitleaks.toml")
        self.assertEqual(args, [
            "gitleaks", "git", "--config", ".gitleaks.toml", "--redact", "--exit-code", "1", "--no-banner",
            "--ignore-gitleaks-allow",
            "--log-opts=--full-history --all --diff-filter=uxdb --no-renames --no-textconv --no-ext-diff --root -m --text",
            ".",
        ])

    def test_allowed_attributes(self) -> None:
        """Allowed attributes, including line-ending normalisation, produce no faults."""
        attributes = (
            ".devcontainer/Dockerfile.praetor text eol=lf\n"
            "*.png binary\n*.py -diff\ndocs/** linguist-documentation\n"
            "\n# Comment\n * -text -binary diff -merge export-ignore\r\n"
            "* text=auto eol=crlf !linguist-generated linguist-language=Python\n"
        )
        self.assertEqual(scan_history.attribute_faults(attributes), [])

    def test_refused_attributes(self) -> None:
        """Each attribute that can change or hide scanned content produces exactly one fault naming it."""
        cases = {
            "*.txt working-tree-encoding=UTF-16LE": "working-tree-encoding",
            "* filter=lfs": "filter",
            "* ident": "ident",
            "* diff=x": "diff",
            "* text=x": "text",
            "* eol=cr": "eol",
            "* !text": "text",
            "* -eol=lf": "eol",
            "[attr]m filter=x": "[attr]",
            '"a b" text': "quoted pattern",
            '\ufeff"a" text': "quoted pattern",
            "\u00a0# filter=lfs": "filter",
        }
        # The loop visits one case per dictionary entry.
        for attributes, expected in cases.items():
            with self.subTest(attributes=attributes):
                faults = scan_history.attribute_faults(attributes)
                self.assertEqual(len(faults), 1, faults)
                self.assertIn(expected, faults[0])

    def test_attribute_line_limit_is_inclusive(self) -> None:
        """An attribute file at the line limit is accepted and one line more is refused."""
        limit = scan_history.MAX_ATTRIBUTE_LINES
        at_limit = "* text\n" * limit
        self.assertEqual(scan_history.attribute_faults(at_limit), [])
        self.assertEqual(scan_history.attribute_faults(at_limit + "\n"), [f"attribute file exceeds {limit} lines"])

    def test_attribute_history_field_limit_and_terminator(self) -> None:
        """Raw attribute history accepts exactly the field limit and rejects excess or unterminated fields."""
        commit, oid = b"1" * 40, b"2" * 40
        record = commit + b"\0\n:000000 100644 " + b"0" * 40 + b" " + oid + b" A\0.gitattributes\0"
        expected = scan_history.AttributeEntry(commit.decode(), ".gitattributes", "100644", oid.decode())
        result = subprocess.CompletedProcess(["git"], 0, stdout=record)
        with (
            mock.patch.object(scan_history, "MAX_ATTRIBUTE_FIELDS", 3),
            mock.patch.object(scan_history.subprocess, "run", return_value=result),
        ):
            self.assertEqual(scan_history.history_attribute_entries(Path.cwd(), {}), [expected])
            # The loop checks two invalid records immediately beyond the accepted boundary.
            for bad_record in (record + commit + b"\0", record[:-1]):
                with self.subTest(record=bad_record):
                    result.stdout = bad_record
                    with self.assertRaisesRegex(ValueError, "unterminated or exceeds 3 NUL-separated fields"):
                        scan_history.history_attribute_entries(Path.cwd(), {})

    def gitleaks_result(self, result: subprocess.CompletedProcess[bytes]) -> tuple[int, bytes, bytes]:
        """Feed a completed gitleaks process to the scanner and capture the relayed byte streams."""
        with (
            io.TextIOWrapper(io.BytesIO(), write_through=True) as output,
            io.TextIOWrapper(io.BytesIO(), write_through=True) as errors,
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
            mock.patch.object(scan_history.subprocess, "run", return_value=result),
        ):
            rc = scan_history.run_gitleaks(Path.cwd(), {})
            return rc, output.buffer.getvalue(), errors.buffer.getvalue()

    def test_gitleaks_error_logs_refuse_success_exit(self) -> None:
        """An error log on either stream fails the scan while its original bytes are preserved."""
        diagnostic = b"::error::Gitleaks logged an error while scanning history.\n"
        lines = (
            b"ERR [git] fatal: unable to read blob\n",
            b"3:01PM ERR [git] fatal: unable to read blob\n",
            b"\x1b[90m3:01PM\x1b[0m \x1b[31mERR\x1b[0m \x1b[1m[git] fatal: unable to read blob\x1b[0m\n",
        )
        report = b"INF no leaks found\r\n"
        # The loop checks the three supported error prefixes on both streams.
        for line in lines:
            with self.subTest(line=line):
                result = subprocess.CompletedProcess(["gitleaks"], 0, line, report)
                self.assertEqual(self.gitleaks_result(result), (1, line + diagnostic, report))
                result = subprocess.CompletedProcess(["gitleaks"], 0, report, line)
                self.assertEqual(self.gitleaks_result(result), (1, report + diagnostic, line))
        warning = b"WRN ERR appears in a message\n"
        result = subprocess.CompletedProcess(["gitleaks"], 0, report, warning)
        self.assertEqual(self.gitleaks_result(result), (0, report, warning))

    def test_main_reports_unexpected_scan_exit(self) -> None:
        """The scan fails and reports an error when gitleaks exits with an unexpected code."""
        result = subprocess.CompletedProcess(["gitleaks"], 2, b"", b"")
        self.assertEqual(self.gitleaks_result(result), (1, b"::error::Gitleaks exited with code 2.\n", b""))

    def test_scan_config_copy_is_outside_checkout_and_removed(self) -> None:
        """Gitleaks reads an exact external config copy that is removed on success, failure and timeout."""
        with tempfile.TemporaryDirectory() as temporary:
            cwd = Path(temporary).resolve() / "checkout"
            cwd.mkdir()
            contents = b'# \xc3\xa9\r\ntitle = "test config"\r\n'
            (cwd / ".gitleaks.toml").write_bytes(contents)

            def scan(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
                """Check the config while gitleaks can read it, then return or raise the staged result."""
                config = Path(args[args.index("--config") + 1])
                self.assertTrue(config.is_absolute(), config)
                self.assertFalse(config.resolve().is_relative_to(cwd), config)
                self.assertEqual(config.read_bytes(), contents)
                if returncode is None:
                    raise subprocess.TimeoutExpired(args, TIMEOUT_S)
                return subprocess.CompletedProcess(args, returncode, b"", b"")

            # The loop checks three subprocess outcomes with the default temp location inside the checkout.
            for returncode in (0, 1, None):
                with (
                    self.subTest(returncode=returncode),
                    mock.patch("tempfile.gettempdir", return_value=str(cwd)),
                    mock.patch.object(scan_history.subprocess, "run", side_effect=scan) as run,
                ):
                    if returncode is None:
                        with self.assertRaises(subprocess.TimeoutExpired):
                            scan_history.run_gitleaks(cwd, {})
                    else:
                        self.assertEqual(scan_history.run_gitleaks(cwd, {}), returncode)
                    run.assert_called_once()
                    args = run.call_args.args[0]
                    config = Path(args[args.index("--config") + 1])
                    self.assertFalse(config.parent.exists(), config.parent)

    def test_main_isolates_git_and_gitleaks_children(self) -> None:
        """Every child drops inherited Git settings and disables global config, system config and replacements."""
        # The comprehension creates five results, one per expected subprocess.
        results = [subprocess.CompletedProcess([], 0, stdout, b"") for stdout in (b"", b"false\n", b"", b"", b"")]
        with (
            mock.patch.dict(os.environ, {"GIT_DIR": "fixture-git-dir"}),
            mock.patch.object(scan_history.subprocess, "run", side_effect=results) as run,
        ):
            self.assertEqual(scan_history.main(), 0)
        self.assertEqual(run.call_count, len(results))
        # The loop checks the five mocked subprocesses from one scan.
        for call in run.call_args_list:
            env = call.kwargs["env"]
            # The comprehension examines at most len(env) entries.
            git_env = {key: value for key, value in env.items() if key.startswith("GIT_")}
            self.assertEqual(git_env, {
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_NO_REPLACE_OBJECTS": "1",
            })
        replay, scan = run.call_args_list[-2:]
        self.assertEqual(replay.args[0][:4], ["git", "log", "-p", "-U0"])
        self.assertEqual(scan.args[0][-2], "--log-opts=" + " ".join(replay.args[0][4:]))
        self.assertIs(replay.kwargs["check"], True)

    def test_main_pins_git_and_gitleaks_to_c_locale(self) -> None:
        """Every Git and gitleaks child uses the C locale without a language override."""
        attribute_record = b"1" * 40 + b"\0\n:000000 100644 " + b"0" * 40 + b" " + b"2" * 40 + b" A\0.gitattributes\0"
        outputs = (b"", b"false\n", attribute_record, b"7\n", b"* text\n", b"", b"")
        # The comprehension creates seven results, one per expected subprocess.
        results = [subprocess.CompletedProcess([], 0, stdout, b"") for stdout in outputs]
        with (
            mock.patch.dict(os.environ, secret_scope.GERMAN_LOCALE),
            mock.patch.object(scan_history.subprocess, "run", side_effect=results) as run,
        ):
            self.assertEqual(scan_history.main(), 0)
        self.assertEqual(run.call_count, len(results))
        # The loop checks the seven mocked subprocesses from one scan.
        for call in run.call_args_list:
            env = call.kwargs["env"]
            self.assertEqual(env.get("LC_ALL"), "C", call.args[0])
            self.assertFalse("LANGUAGE" in env, call.args[0])

    def test_main_stops_when_git_index_read_fails(self) -> None:
        """The scan fails with an error and runs no further command when the git index read fails."""
        output = io.StringIO()
        error = subprocess.CalledProcessError(128, ["git", "ls-files", "--cached", "-z"])
        with mock.patch.object(scan_history.subprocess, "run", side_effect=error) as run:
            with contextlib.redirect_stdout(output):
                self.assertNotEqual(scan_history.main(), 0)
        run.assert_called_once()
        self.assertIn("::error::Secret history scan failed:", output.getvalue())


class ScanHistoryReplayTests(unittest.TestCase):
    resolve_gitleaks = secret_scope.GitleaksReplayTests.resolve_gitleaks

    def setUp(self) -> None:
        """Create a temporary git repository with the gitleaks config and an environment without GIT_ variables."""
        self.binary = self.resolve_gitleaks()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.env = secret_scope.isolated_git_env()
        self.git("init", "--initial-branch=main", "--template=")
        shutil.copyfile(secret_scope.GITLEAKS_PATH, self.repo / ".gitleaks.toml")

    def invoke(self, args: list[str], *, check: bool = False, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        """Run a command in the test repository with the scrubbed environment and return the result."""
        return subprocess.run(
            args, cwd=cwd or self.repo, env=self.env, timeout=TIMEOUT_S, capture_output=True, text=True, check=check,
        )

    def git(self, *args: str) -> str:
        """Run Git with a fixed identity and signing disabled, and return stdout on success."""
        return self.invoke([
            "git", "-c", "user.name=Secret Scan Tests", "-c", "user.email=secret-scan@example.invalid",
            "-c", "commit.gpgsign=false", *args,
        ], check=True).stdout

    def write(self, name: str, content: str) -> None:
        """Write the content to a file in the test repository and create missing parent directories."""
        target = self.repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")

    def commit(self, name: str, content: str) -> None:
        """Write the content to a file in the test repository and commit it."""
        self.write(name, content)
        self.commit_path(name)

    def commit_path(self, name: str) -> None:
        """Stage the given path in the test repository and commit it."""
        self.git("add", "--", name)
        self.git("commit", "-m", f"Add {name}")

    def commit_planted_value(self, name: str = "settings.txt", suffix: str = "", *, prefix: str = "") -> None:
        """Commit a file holding the planted token with the given prefix and suffix."""
        parts = ("ghp_", *secret_scope.PLANTED_VALUE_CHUNKS, "4Ht8")
        value = "".join(parts)
        self.commit(name, f"{prefix}{value}{suffix}\n")

    def old_scan(self, *options: str) -> subprocess.CompletedProcess[str]:
        """Run gitleaks over the repository history with the given extra options and return the result."""
        return self.invoke([
            self.binary, "git", "--config", ".gitleaks.toml", "--redact", "--exit-code", "1", "--no-banner",
            *options, ".",
        ])

    def fixed_scan(self, *options: str) -> subprocess.CompletedProcess[str]:
        """Run gitleaks with the scan script's arguments and any extra report options."""
        args = scan_history.gitleaks_args(self.binary, ".gitleaks.toml")
        return self.invoke([*args[:-1], *options, args[-1]])

    def run_script(self, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        """Run the history scan script in the test repository and return the result."""
        return self.invoke([sys.executable, "-I", "-B", str(tool_loader.ROOT / MODULE_PATH)], cwd=cwd)

    def assert_exit(self, result: subprocess.CompletedProcess[str], expected: int) -> None:
        """Assert that the result has the expected exit code."""
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def assert_detected(self, result: subprocess.CompletedProcess[str], count: int = 1) -> None:
        """Assert that the result is exit code 1 and reports exactly the given number of leaks."""
        self.assert_exit(result, 1)
        self.assertRegex(result.stderr, leak_count_pattern(count))

    def assert_reported_finding(self, rule_id: str, path: str) -> None:
        """Run Gitleaks and assert that its JSON report contains exactly one finding for the rule and path."""
        self.assert_detected(self.fixed_scan("--report-format", "json", "--report-path", "report.json"))
        findings = json.loads((self.repo / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(len(findings), 1)
        self.assertEqual((findings[0]["RuleID"], findings[0]["File"]), (rule_id, path))

    def test_inline_allow_cannot_hide_a_finding(self) -> None:
        """A gitleaks:allow comment does not hide a planted finding."""
        self.commit_planted_value(suffix=" # gitleaks:allow")
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def test_root_diff_attribute_cannot_hide_a_finding(self) -> None:
        """A root diff attribute does not hide a planted finding."""
        self.commit_planted_value()
        self.commit(".gitattributes", "* -diff\n")
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def test_nested_binary_attribute_cannot_hide_a_finding(self) -> None:
        """A nested binary attribute does not hide a planted finding."""
        self.commit_planted_value("sub/settings.txt")
        self.commit("sub/.gitattributes", "* binary\n")
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def test_forcing_text_keeps_side_branch_in_scope(self) -> None:
        """Forcing text mode keeps a finding on a side branch in scope."""
        self.commit("README.md", "Clean main branch.\n")
        self.git("switch", "-c", "side")
        self.commit_planted_value()
        self.git("switch", "main")
        self.assert_detected(self.old_scan())
        self.assert_exit(self.old_scan("--log-opts=--text"), 0)
        self.assert_detected(self.fixed_scan())

    def create_symlink(self, name: str, target: str) -> Path:
        """Create a symlink in the test repository, failing or skipping when the platform refuses it."""
        link = self.repo / name
        try:
            os.symlink(target, link)
        except (NotImplementedError, OSError) as error:
            reason = f"Cannot create a symlink in the test repository: {error}"
            if os.environ.get("FAE_REQUIRE_GITLEAKS") == "1":
                self.fail(reason)
            self.skipTest(reason)
        return link

    def test_type_change_is_scanned(self) -> None:
        """A file changed from a symlink to a regular file with a planted value is scanned."""
        name = "settings.txt"
        link = self.create_symlink(name, "target")
        self.commit_path(name)
        link.unlink()
        self.commit_planted_value(name)
        self.assert_exit(self.old_scan(ROUND_ONE_LOG_OPTS), 0)
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan())

    def start_merge_with_side_branch(self) -> None:
        """Start merging the side branch into main and leave the merge uncommitted."""
        self.commit("README.md", "Clean main branch.\n")
        self.git("switch", "-c", "side")
        self.commit("side.txt", "Clean side branch.\n")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "--no-commit", "side")

    def test_content_added_by_merge_is_scanned(self) -> None:
        """Content committed while resolving a merge is scanned against both merge parents."""
        self.start_merge_with_side_branch()
        self.commit_planted_value()
        self.assert_exit(self.old_scan(ROUND_ONE_LOG_OPTS), 0)
        self.assert_exit(self.old_scan(), 0)
        self.assert_detected(self.fixed_scan(), count=2)

    def planted_fingerprint(self) -> str:
        """Commit the planted value, check one github-pat finding and return its fingerprint line."""
        self.commit_planted_value()
        self.assert_detected(self.old_scan("--report-format", "json", "--report-path", "report.json"))
        findings = json.loads((self.repo / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["RuleID"], "github-pat")
        return findings[0]["Fingerprint"] + "\n"

    def assert_ignore_refused(self, name: str) -> None:
        """Assert that the script fails with one error line naming the ignore file."""
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        self.assertTrue(lines[0].startswith("::error::"), lines[0])
        self.assertIn(name, lines[0])
        self.assertEqual(result.stderr, "")

    def test_script_refuses_tracked_root_ignore_file(self) -> None:
        """The script refuses a tracked root ignore file that would suppress a finding."""
        self.commit(".gitleaksignore", self.planted_fingerprint())
        self.assert_exit(self.old_scan(), 0)
        self.assert_ignore_refused(".gitleaksignore")

    def test_script_refuses_untracked_root_ignore_file(self) -> None:
        """The script refuses an untracked root ignore file that would suppress a finding."""
        self.write(".gitleaksignore", self.planted_fingerprint())
        self.assert_exit(self.old_scan(), 0)
        self.assert_ignore_refused(".gitleaksignore")

    def test_script_refuses_nested_tracked_ignore_file(self) -> None:
        """The script refuses a tracked nested ignore file."""
        name = "sub/.gitleaksignore"
        self.commit(name, self.planted_fingerprint())
        self.assert_detected(self.old_scan())
        self.assert_ignore_refused(name)

    def test_script_exits_one_for_a_plain_finding(self) -> None:
        """The script exits with code 1 for a planted finding."""
        self.commit_planted_value()
        self.assert_detected(self.run_script())

    def test_script_exits_zero_for_clean_history(self) -> None:
        """The script exits with code 0 for a clean history."""
        self.commit("README.md", "Clean history.\n")
        self.assert_exit(self.run_script(), 0)

    def test_inherited_path_allowlist_skips_root_policy(self) -> None:
        """Pin a known limit of the inherited defaults so a Gitleaks upgrade that scans this path fails here."""
        policy = (self.repo / ".gitleaks.toml").read_text(encoding="utf-8")
        self.commit_path(".gitleaks.toml")
        self.commit_planted_value(".gitleaks.toml", prefix=policy + "\n# ")
        self.assert_exit(self.run_script(), 0)

    def test_inherited_path_allowlist_leaves_notes_in_scope(self) -> None:
        """Require the script to reject the same comment in notes.txt and Gitleaks to report github-pat."""
        self.commit_planted_value("notes.txt", prefix="# ")
        self.assert_detected(self.run_script())
        self.assert_reported_finding("github-pat", "notes.txt")

    def test_inherited_value_allowlist_skips_pat_containing_false(self) -> None:
        """Pin a known limit of the inherited defaults so an upgrade that reports this token fails here."""
        value = "".join(("ghp_", "zx9Qm7Lp4vBn8kRt", "false", "2wYc6hJf3gDs5pW"))
        self.commit("notes.txt", value + "\n")
        self.assert_exit(self.run_script(), 0)

    def test_script_detects_a_finding_in_historical_root_config(self) -> None:
        """With a fixture rule, an external config copy exposes the token in the root config on another ref."""
        config_name = ".gitleaks.toml"
        # This fixture isolates the config-path skip from the inherited global path allow-list.
        config = '[[rules]]\nid = "planted-token"\nregex = "ghp_[0-9a-zA-Z]{36}"\n'
        self.commit(config_name, config)
        self.git("switch", "-c", "historical-config")
        self.commit_planted_value(config_name, prefix=config + "\n# ")
        self.git("switch", "main")
        old_args = scan_history.gitleaks_args(self.binary, config_name)
        self.assert_exit(self.invoke(old_args), 0)
        self.assert_detected(self.run_script())

    def test_rename_outside_the_allowlisted_path_is_reported(self) -> None:
        """Renaming an allowed digest unchanged produces one finding at the new path."""
        original, renamed = secret_scope.MANIFEST_REL_PATH, secret_scope.OTHER_REL_PATH
        self.commit(original, secret_scope.manifest_fixture_text("".join(secret_scope.KNOWN_DIGEST_PARTS)))
        self.assert_exit(self.run_script(), 0)
        self.git("config", "--local", "diff.renames", "true")
        self.git("mv", "--", original, renamed)
        self.git("commit", "-m", "Rename manifest")
        self.assert_exit(self.old_scan("--ignore-gitleaks-allow", OLD_LOG_OPTS), 0)
        self.assert_detected(self.run_script())
        self.assert_reported_finding("generic-api-key", renamed)

    def test_script_refuses_incomplete_git_patch_walk(self) -> None:
        """With German locale settings, a missing blob fails the replay with English Git diagnostics."""
        self.commit("README.md", "Ordinary data.\n")
        oid = self.git("rev-parse", "HEAD:README.md").strip()
        (self.repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        with mock.patch.dict(os.environ, secret_scope.GERMAN_LOCALE):
            self.env = secret_scope.isolated_git_env()
            old = self.fixed_scan()
            self.assert_exit(old, 0)
            self.assertIn("[git] fatal:", old.stderr)
            # The Python entry point inherits German settings so it must reset the locale itself.
            with mock.patch.dict(self.env, secret_scope.GERMAN_LOCALE):
                result = self.run_script()
        self.assert_exit(result, 1)
        self.assertIn("::error::Git history replay failed:", result.stdout)
        self.assertIn("fatal:", result.stderr)
        self.assertNotIn("::error::Gitleaks logged an error", result.stdout)
        self.assertNotIn("leaks found", result.stderr)

    def test_script_forces_root_diffs_with_show_root_disabled(self) -> None:
        """The scan and attribute walk both include root changes with log.showRoot disabled."""
        self.write(".gitattributes", "* text\n")
        self.git("add", ".gitattributes")
        self.commit_planted_value()
        self.git("config", "--local", "log.showRoot", "false")
        self.assert_exit(self.old_scan("--ignore-gitleaks-allow", OLD_LOG_OPTS), 0)
        self.assert_detected(self.run_script())
        entries = scan_history.history_attribute_entries(self.repo, self.env)
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0].commit, entries[0].path), (self.head(), ".gitattributes"))

    def test_script_ignores_replacement_commit_trees(self) -> None:
        """Replacing the only commit with an empty tree leaves its original finding in scope."""
        self.commit_planted_value()
        original = self.head()
        self.git("rm", "settings.txt")
        empty_tree = self.git("write-tree").strip()
        replacement = self.git("commit-tree", empty_tree, "-m", "Replacement root").strip()
        self.git("replace", original, replacement)
        self.assert_exit(self.fixed_scan(), 0)
        self.assert_detected(self.run_script())

    def test_script_refuses_shallow_clone_and_scans_full_clone(self) -> None:
        """A shallow clone drops the planted commit and is refused, while a full clone reports it."""
        self.commit_planted_value()
        self.git("rm", "settings.txt")
        self.git("commit", "-m", "Remove fixture file")
        shallow, full = self.repo / "shallow", self.repo / "full"
        source = self.repo.as_uri()
        # The loop creates two local clones, one shallow and one full.
        for clone, options in ((shallow, ("--depth", "1")), (full, ())):
            self.git("clone", "--template=", *options, source, str(clone))
            shutil.copyfile(secret_scope.GITLEAKS_PATH, clone / ".gitleaks.toml")
        result = self.run_script(shallow)
        self.assert_exit(result, 1)
        self.assertRegex(result.stdout, r"(?m)^::error::.*shallow clone")
        self.assert_detected(self.run_script(full))

    def head(self) -> str:
        """Return the commit id of HEAD in the test repository."""
        return self.invoke(["git", "rev-parse", "HEAD"], check=True).stdout.strip()

    def assert_attributes_refused(self, *faults: tuple[str, str, str]) -> None:
        """Assert that the script refuses with exactly one error per expected commit, path and attribute."""
        result = self.run_script()
        self.assert_exit(result, 1)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), len(faults), result.stdout + result.stderr)
        # The loop visits the expected faults once each.
        for commit, path, attribute in faults:
            expected = rf"(?m)^::error::{commit} {re.escape(repr(path))}: .*{re.escape(attribute)}"
            self.assertRegex(result.stdout, expected)
        self.assertEqual(result.stderr, "")

    def test_script_refuses_encoding_that_hides_a_finding(self) -> None:
        """The script refuses an encoding attribute that hides a finding from the old scan."""
        self.commit(".gitattributes", "*.txt working-tree-encoding=UTF-16LE\n")
        attributes_commit = self.head()
        self.commit_planted_value("s.txt", prefix="token  = ")
        self.assertEqual((self.repo / "s.txt").stat().st_size, 50)
        self.assert_exit(self.old_scan("--ignore-gitleaks-allow", OLD_LOG_OPTS), 0)
        self.assert_detected(self.invoke([
            self.binary, "dir", "--config", ".gitleaks.toml", "--redact", "--exit-code", "1", "--no-banner", ".",
        ]))
        self.assert_attributes_refused((attributes_commit, ".gitattributes", "working-tree-encoding"))

    def test_script_checks_root_and_nested_attribute_paths(self) -> None:
        """The script checks attribute files at the root and in subdirectories."""
        self.commit(".gitattributes", "* ident diff=driver\n")
        root_commit = self.head()
        self.commit("sub/.gitattributes", "* filter=lfs\n")
        self.assert_attributes_refused(
            (root_commit, ".gitattributes", "'ident'"),
            (root_commit, ".gitattributes", "'diff'"),
            (self.head(), "sub/.gitattributes", "'filter'"),
        )

    def test_script_refuses_deleted_attributes(self) -> None:
        """The script refuses a refused attribute even after a later commit deletes its file."""
        self.commit(".gitattributes", "* filter=lfs\n")
        attributes_commit = self.head()
        self.git("rm", "--", ".gitattributes")
        self.git("commit", "-m", "Delete attributes")
        self.assert_attributes_refused((attributes_commit, ".gitattributes", "filter"))

    def test_script_refuses_attributes_added_by_merge(self) -> None:
        """The script refuses attributes added by a merge commit."""
        self.start_merge_with_side_branch()
        self.commit(".gitattributes", "* filter=lfs\n")
        self.assert_attributes_refused((self.head(), ".gitattributes", "filter"))

    def test_script_refuses_attributes_on_side_ref(self) -> None:
        """The script refuses attributes committed on a side ref."""
        self.commit("README.md", "Clean main branch.\n")
        self.git("switch", "-c", "side")
        self.commit(".gitattributes", "* filter=lfs\n")
        attributes_commit = self.head()
        self.git("switch", "main")
        self.assert_attributes_refused((attributes_commit, ".gitattributes", "filter"))

    def test_script_refuses_non_regular_attribute_mode(self) -> None:
        """The script refuses an attribute file that is a symlink."""
        self.create_symlink(".gitattributes", "* text")
        self.commit_path(".gitattributes")
        self.assert_attributes_refused((self.head(), ".gitattributes", "mode 120000"))

    def test_script_refuses_oversized_attribute_blob(self) -> None:
        """The script refuses an attribute blob above the byte limit."""
        self.commit(".gitattributes", "#" * (scan_history.MAX_ATTRIBUTE_BYTES + 1))
        self.assert_attributes_refused((self.head(), ".gitattributes", "attribute blob exceeds"))

    def test_script_accepts_attribute_blob_at_byte_limit(self) -> None:
        """An attribute blob of exactly MAX_ATTRIBUTE_BYTES bytes is accepted."""
        limit = scan_history.MAX_ATTRIBUTE_BYTES
        self.commit(".gitattributes", ("#" + " " * 62 + "\n") * (limit // 64))
        self.assertEqual(int(self.git("cat-file", "-s", "HEAD:.gitattributes")), limit)
        self.assert_exit(self.run_script(), 0)

    def test_attribute_blob_limit_is_inclusive(self) -> None:
        """The attribute blob count limit accepts the limit and refuses one more blob."""
        self.commit(".gitattributes", "* text\n")
        with mock.patch.object(scan_history, "MAX_ATTRIBUTE_BLOBS", 1):
            self.assertFalse(scan_history.refuse_history_attributes(self.repo, self.env))
            self.commit("sub/.gitattributes", "* -text\n")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertTrue(scan_history.refuse_history_attributes(self.repo, self.env))
        self.assertIn("::error::", output.getvalue())
        self.assertIn("history exceeds the attribute blob limit (1)", output.getvalue())

    def test_script_scans_with_allowed_attributes(self) -> None:
        """The script scans normally and detects a planted finding when attributes are allowed."""
        self.commit(".gitattributes", "* text eol=lf\n")
        self.assert_exit(self.run_script(), 0)
        self.commit_planted_value()
        self.assert_detected(self.run_script())

    def test_script_reports_finding_after_crlf_normalisation(self) -> None:
        """A CRLF-terminated fixture normalised by text and eol still produces a finding."""
        self.commit(".gitattributes", "* text eol=crlf\n")
        self.commit_planted_value(suffix="\r")
        stored_bytes = int(self.git("cat-file", "-s", "HEAD:settings.txt"))
        self.assertEqual(stored_bytes, (self.repo / "settings.txt").stat().st_size - 1)
        self.assert_detected(self.run_script())

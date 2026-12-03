#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan with the pinned Semgrep rules and check all inline suppressions."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

RULE_DIRS = ("python", "yaml/github-actions")
MAX_EXCEPTIONS = 64
SCAN_PATH = "tools/semgrep_scan/scan.py"


def base_argv(semgrep: str, rules_dir: Path) -> list[str]:
    """Build the scanner arguments shared by the checkout scan and scope tests."""
    command = [
        semgrep, "scan", "--metrics=off", "--disable-version-check", "--error", "--strict",
        "--no-rewrite-rule-ids", "--max-target-bytes=0",
    ]
    # RULE_DIRS contains two pinned config directories.
    for directory in RULE_DIRS:
        command.extend(("--config", str(rules_dir / directory)))
    return command


def exception_entries(entries: object) -> list[dict]:
    """Validate the list and string path field shared by both exception lists."""
    if not isinstance(entries, list) or len(entries) > MAX_EXCEPTIONS:
        raise ValueError(f"exceptions: expected a list of at most {MAX_EXCEPTIONS} entries")
    # The validated list contains at most MAX_EXCEPTIONS entries.
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("exceptions: expected every entry to be an object with a string path")
    return entries


def exclude_args(entries: object) -> list[str]:
    """Anchor each validated exception path at the repository root."""
    arguments = []
    # exception_entries returns at most MAX_EXCEPTIONS entries.
    for entry in exception_entries(entries):
        arguments.extend(("--exclude", "/" + entry["path"]))
    return arguments


def unlisted_inline_findings(results: list[dict], entries: object) -> list[dict]:
    """Return findings whose exact path and rule ID have no inline exception."""
    rules_by_path: dict[str, set[str]] = {}
    # exception_entries returns at most MAX_EXCEPTIONS entries.
    for entry in exception_entries(entries):
        rules = entry.get("rules")
        # A rules list contains at most len(rules) items to validate.
        if not isinstance(rules, list) or not all(isinstance(rule, str) for rule in rules):
            raise ValueError("inline exceptions: expected every entry to have a list of string rule IDs")
        rules_by_path.setdefault(entry["path"], set()).update(rules)
    # The comprehension visits at most len(results) findings.
    return [result for result in results if result["check_id"] not in rules_by_path.get(result["path"], ())]


def tracked_ignore_file(paths: list[str]) -> str | None:
    """Return the first tracked path named .semgrepignore, if present."""
    # The search checks at most len(paths) entries from the Git index.
    return next((path for path in paths if path.rsplit("/", 1)[-1] == ".semgrepignore"), None)


def scanned_checkout(report: object) -> bool:
    """Require the scan to include this module as a checkout canary."""
    if not isinstance(report, dict) or not isinstance(report.get("paths"), dict):
        return False
    scanned = report["paths"].get("scanned")
    return isinstance(scanned, list) and SCAN_PATH in scanned


def check_tracked_ignores(git_env: dict[str, str]) -> None:
    """Reject tracked Semgrep ignore files at any depth."""
    tracked = subprocess.run(
        ["git", "ls-files", "--cached", "-z"], env=git_env, capture_output=True, timeout=30, check=True,
    )
    ignored = tracked_ignore_file(os.fsdecode(tracked.stdout).split("\0"))
    if ignored is not None:
        raise ValueError(f"Tracked .semgrepignore is forbidden: {ignored!r}")


def run_semgrep(arguments: list[str], report_path: Path, git_env: dict[str, str], *, capture: bool = False) -> int:
    """Run Semgrep and write its JSON report with optional text capture."""
    # A literal executable lets the pinned rules verify the subprocess target.
    completed = subprocess.run(
        ["semgrep", *arguments, f"--json-output={report_path}"],
        env=git_env, timeout=300, check=False, capture_output=capture,
    )
    return completed.returncode


def read_scan_report(report_path: Path, status: int) -> dict:
    """Require the checkout canary, an empty errors list and consistent findings."""
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if not scanned_checkout(report):
        raise ValueError(f"{report_path.name} must list {SCAN_PATH} in paths.scanned")
    if report.get("errors") != []:
        raise ValueError(f"{report_path.name} must have an empty errors list")
    results = report.get("results")
    if not isinstance(results, list) or bool(results) != (status == 1):
        raise ValueError(f"{report_path.name} findings do not match Semgrep exit status {status}")
    return report


def scan_checkout(rules_dir: Path, exclusions: list[str], inline_entries: object) -> int:
    """Run the primary scan and check which findings inline comments suppressed."""
    # The comprehension visits at most len(os.environ) inherited variables.
    git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    check_tracked_ignores(git_env)
    _, *arguments = base_argv("semgrep", rules_dir)
    arguments.extend(exclusions)
    with tempfile.TemporaryDirectory() as temp:
        primary_path = Path(temp) / "primary.json"
        status = run_semgrep(arguments, primary_path, git_env)
        if status != 0:
            return status
        report = read_scan_report(primary_path, status)
        inline_path = Path(temp) / "inline.json"
        status = run_semgrep([*arguments, "--disable-nosem"], inline_path, git_env, capture=True)
        if status not in (0, 1):
            print(f"::error::Semgrep scan with inline suppressions disabled exited {status}")
            return status
        inline_report = read_scan_report(inline_path, status)
    unlisted = unlisted_inline_findings(inline_report["results"], inline_entries)
    # Every unlisted result came from the inline report, so there are at most len(unlisted) diagnostics.
    for result in unlisted:
        location = f'{result["path"]}:{result["start"]["line"]}'
        print(f'::error::{location}: unlisted inline suppression for {result["check_id"]}')
    if unlisted:
        return 1
    print(f"Semgrep scanned {len(report['paths']['scanned'])} files.")
    return 0


def main() -> int:
    """Read the CI scan inputs and report any failure to verify the scan."""
    try:
        rules_dir = Path(os.environ["FAE_SEMGREP_RULES"])
        entries = json.loads(Path(".config/semgrep/exceptions.json").read_text(encoding="utf-8"))
        inline_entries = json.loads(Path(".config/semgrep/inline-exceptions.json").read_text(encoding="utf-8"))
        return scan_checkout(rules_dir, exclude_args(entries), inline_entries)
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

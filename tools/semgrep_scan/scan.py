#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan the checkout with the pinned Semgrep rules and exact-file exceptions."""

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
        "--no-rewrite-rule-ids",
    ]
    # RULE_DIRS contains two pinned config directories.
    for directory in RULE_DIRS:
        command.extend(("--config", str(rules_dir / directory)))
    return command


def exclude_args(entries: object) -> list[str]:
    """Anchor each validated exception path at the repository root."""
    if not isinstance(entries, list) or len(entries) > MAX_EXCEPTIONS:
        raise ValueError(f"exceptions: expected a list of at most {MAX_EXCEPTIONS} entries")
    arguments = []
    # The validated list contains at most MAX_EXCEPTIONS entries.
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("exceptions: expected every entry to be an object with a string path")
        arguments.extend(("--exclude", "/" + entry["path"]))
    return arguments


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


def scan_checkout(rules_dir: Path, exclusions: list[str]) -> int:
    """Check the Git index, run Semgrep and verify the scope of a clean scan."""
    # The comprehension visits at most len(os.environ) inherited variables.
    git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    tracked = subprocess.run(
        ["git", "ls-files", "--cached", "-z"], env=git_env, capture_output=True, timeout=30, check=True,
    )
    ignored = tracked_ignore_file(os.fsdecode(tracked.stdout).split("\0"))
    if ignored is not None:
        raise ValueError(f"Tracked .semgrepignore is forbidden: {ignored!r}")

    _, *arguments = base_argv("semgrep", rules_dir)
    with tempfile.TemporaryDirectory() as temp:
        report_path = Path(temp) / "report.json"
        # A literal executable lets the pinned rules verify the subprocess target.
        completed = subprocess.run(
            ["semgrep", *arguments, *exclusions, f"--json-output={report_path}"],
            env=git_env, timeout=300, check=False,
        )
        if completed.returncode != 0:
            return completed.returncode
        report = json.loads(report_path.read_text(encoding="utf-8"))
    if not scanned_checkout(report):
        raise ValueError(f"Semgrep report must list {SCAN_PATH} in paths.scanned")
    print(f"Semgrep scanned {len(report['paths']['scanned'])} files.")
    return 0


def main() -> int:
    """Read the CI scan inputs and report any failure to verify the scan."""
    try:
        rules_dir = Path(os.environ["FAE_SEMGREP_RULES"])
        entries = json.loads(Path(".config/semgrep/exceptions.json").read_text(encoding="utf-8"))
        return scan_checkout(rules_dir, exclude_args(entries))
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

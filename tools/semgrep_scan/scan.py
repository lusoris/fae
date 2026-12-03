#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan the checkout with the pinned Semgrep rules and exact-file exceptions."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

RULE_DIRS = ("python", "yaml/github-actions")
MAX_EXCEPTIONS = 64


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


def exclude_args(entries: list[dict[str, str]]) -> list[str]:
    """Anchor each validated exception path at the repository root."""
    if len(entries) > MAX_EXCEPTIONS:
        raise ValueError(f"exceptions: expected a list of at most {MAX_EXCEPTIONS} entries")
    arguments = []
    # The validated list contains at most MAX_EXCEPTIONS entries.
    for entry in entries:
        path = entry["path"]
        arguments.extend(("--exclude", "/" + path))
    return arguments


def main() -> int:
    """Read the CI scan inputs and return the scanner's exit code."""
    rules_dir = Path(os.environ["FAE_SEMGREP_RULES"])
    entries = json.loads(Path(".config/semgrep/exceptions.json").read_text(encoding="utf-8"))
    _, *arguments = base_argv("semgrep", rules_dir)
    # A literal executable lets the pinned rules verify the subprocess target.
    return subprocess.run(
        ["semgrep", *arguments, *exclude_args(entries)], timeout=300, check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Refuse tracked or root .gitleaksignore paths so findings can only be exempted in .gitleaks.toml.

The scan excludes commits reached through submodule gitlinks and files inside archives.
"""

import os
import subprocess
from pathlib import Path

IGNORE_NAME = ".gitleaksignore"
# The --all option starts from every ref and HEAD.
# The --full-history option disables history pruning at merges by following every parent.
# The --diff-filter=uxdb option keeps added, modified, renamed, copied and type-changed entries by excluding
# only unmerged, unknown, deleted and broken pairs.
# The --text option forces patches for binary-marked files and files with the -diff attribute.
# The -m option diffs merge commits against each parent.
LOG_OPTS = "--log-opts=--full-history --all --diff-filter=uxdb --text -m"
SCAN_TIMEOUT_S = 120


def first_gitleaksignore(tracked_paths: list[str]) -> str | None:
    """Return the first tracked Git path whose final component is .gitleaksignore."""
    # The loop visits at most len(tracked_paths) paths.
    for path in tracked_paths:
        if path.rpartition("/")[2] == IGNORE_NAME:
            return path
    return None


def refused_ignore_path(cwd: Path, env: dict[str, str]) -> str | None:
    """Read the Git index and return the first forbidden ignore path in it or at the root."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "-z"],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=SCAN_TIMEOUT_S,
        check=True,
    )
    tracked_ignore = first_gitleaksignore(os.fsdecode(listed.stdout).split("\0"))
    if tracked_ignore is not None:
        return tracked_ignore
    try:
        (cwd / IGNORE_NAME).lstat()
    except FileNotFoundError:
        return None
    return IGNORE_NAME


def gitleaks_args(binary: str, config: str) -> list[str]:
    """Build the redacted history scan with inline suppressions disabled and Git patches forced to text."""
    return [
        binary,
        "git",
        "--config",
        config,
        "--redact",
        "--exit-code",
        "1",
        "--no-banner",
        "--ignore-gitleaks-allow",
        LOG_OPTS,
        ".",
    ]


def main() -> int:
    """Run the history scan only when the checkout passes the ignore-file check."""
    # The comprehension examines at most len(os.environ) inherited entries.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        cwd = Path.cwd()
        ignore_path = refused_ignore_path(cwd, env)
        if ignore_path is not None:
            print(f"::error::Forbidden gitleaks ignore path {ignore_path!r}. Use .gitleaks.toml for exceptions.")
            return 1
        result = subprocess.run(
            gitleaks_args("gitleaks", ".gitleaks.toml"),
            cwd=cwd,
            env=env,
            timeout=SCAN_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        print(f"::error::Secret history scan failed: {error}")
        return 1
    if result.returncode not in (0, 1):
        print(f"::error::Gitleaks exited with code {result.returncode}.")
        return 1
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

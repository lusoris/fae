# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Read the Git index and detect entries that can change checkout content."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ATTRIBUTES = ("filter", "working-tree-encoding")
ALLOWED_MODES = frozenset({"100644", "100755"})
ALLOWED_VALUES = frozenset({"unspecified", "unset"})
Entry = tuple[str, int, str]
FilterValues = dict[tuple[str, str], str]


def git_environment() -> dict[str, str]:
    """Remove inherited Git overrides before inspecting the checkout."""
    # The comprehension visits at most len(os.environ) inherited variables.
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def tracked_entries(cwd: Path, *, env: dict[str, str] | None = None) -> list[Entry]:
    """Return mode, stage and path for each index entry."""
    completed = subprocess.run(
        ["git", "ls-files", "--cached", "-s", "-z"], cwd=cwd,
        env=git_environment() if env is None else env, capture_output=True, timeout=30, check=True,
    )
    records = os.fsdecode(completed.stdout).split("\0")[:-1]
    entries = []
    # Git emits at most len(records) index entries.
    for record in records:
        header, path = record.split("\t", 1)
        mode, _, stage = header.split()
        entries.append((mode, int(stage), path))
    return entries


def filter_values(cwd: Path, paths: list[str], *, env: dict[str, str] | None = None) -> FilterValues:
    """Return Git's filter and encoding values keyed by path and attribute."""
    data = os.fsencode("\0".join(paths) + "\0") if paths else b""
    completed = subprocess.run(
        ["git", "check-attr", "-z", "--stdin", "filter", "working-tree-encoding"],
        cwd=cwd, input=data, env=git_environment() if env is None else env, capture_output=True, timeout=30, check=True,
    )
    fields = os.fsdecode(completed.stdout).split("\0")[:-1]
    # Git emits at most len(fields) // 3 triples of path, attribute and value.
    return {(path, attribute): value for path, attribute, value in zip(fields[::3], fields[1::3], fields[2::3])}


def entry_fault(mode: str, stage: int, path: str, values: FilterValues) -> str | None:
    """Return the first unsupported index or attribute setting for this entry."""
    if mode not in ALLOWED_MODES:
        return f"unsupported Git mode {mode}"
    if stage != 0:
        return f"unsupported Git stage {stage}"
    # ATTRIBUTES contains two Git attribute names.
    for attribute in ATTRIBUTES:
        value = values.get((path, attribute))
        if value not in ALLOWED_VALUES:
            return f"unsupported Git attribute {attribute}: {value!r}"
    return None


def tree_faults(entries: list[Entry], values: FilterValues) -> dict[str, str]:
    """Return one fault per path with unsupported index or attribute settings."""
    faults = {}
    # The index has at most len(entries) entries, including conflict stages.
    for mode, stage, path in entries:
        fault = entry_fault(mode, stage, path, values)
        if fault is not None:
            faults.setdefault(path, fault)
    return faults

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan the checkout with pinned Semgrep rules, including suffixless Python targets."""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from types import ModuleType

RULE_DIRS = ("python", "yaml/github-actions")
MAX_EXCEPTIONS = 64
INTERVALS = {"B": 3, "C": 10, "D": 120}
FIELDS = ("path", "rules", "reason", "category", "entered", "expires")
MAX_RULES = 32
FILE_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
RULE_ID = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
MAX_MISSING_DIAGNOSTICS = 20
MAX_REVIEWED_TEXT_BYTES = 16_384
# These exact non-Python files produce parse errors when forced through Python rules.
REVIEWED_SUFFIXLESS_TEXT = {
    ".agents/skills/adhd-format/LICENSE": "8acbb618089b738404f76ac60fca1aaa995d9a87995eddf95f0b777acd7f7d2c",
    ".agents/skills/caveman/LICENSE": "94fe75d355887f84ee7eefca68e06d8d082a23dad47a8e1f58a94d98900edf5b",
    ".agents/skills/social-text/LICENSE": "8acbb618089b738404f76ac60fca1aaa995d9a87995eddf95f0b777acd7f7d2c",
    ".clang-tidy": "9a205a0436137a56978084287998b72e84eac463f313782e1919fc8441e80f1e",
    ".claude/skills/adhd-format/LICENSE": "8acbb618089b738404f76ac60fca1aaa995d9a87995eddf95f0b777acd7f7d2c",
    ".claude/skills/caveman/LICENSE": "94fe75d355887f84ee7eefca68e06d8d082a23dad47a8e1f58a94d98900edf5b",
    ".claude/skills/social-text/LICENSE": "8acbb618089b738404f76ac60fca1aaa995d9a87995eddf95f0b777acd7f7d2c",
    ".editorconfig": "2ecc61685956442a89e3fd3df42b5a0e96ee8df458ce3bf37f21bb43b24cb3ee",
    ".gitattributes": "97aa18937c5f8224dc2328e8c450e7be9491400c401413f27f85189e361335c9",
    ".gitignore": "c11edcdedb48cf29cb12c46904f47db33d513702ff947fbb09702b88b61f94db",
    ".windsurfrules": "31ce93bbbf7cc21b1580709826c8f5321839322ef3d41464e86addf1c62ba4d5",
    "LICENSE": "57fb42fbcd0b037ce528ed8f72f1ec095d67bc6825ecf1448ff39be1fe68a4b4",
    "Makefile": "f16df2dae459fc4b4c3716d53169466837fdf1577757667214ed9ebd6612ab01",
    "handoff/evidence/recent/FAE-v0.43-delta/SHA256SUMS": "e1627abb18985ee9e91195193d9ce54843be07bd6488fa8b4d8454dbaefa2c01",
    "handoff/evidence/recent/FAE-v0.44-delta/SHA256SUMS": "7ecead278249330036cf25ab4a8268835338869a0eb3cc350716b97e81a43863",
    "handoff/evidence/recent/FAE-v0.45-delta/SHA256SUMS": "ffa6e3e66cd41e3a3187436d6c2eb076a12542e14432454bea85b2fde0736145",
    "handoff/evidence/recent/FAE-v0.46-delta/SHA256SUMS": "a86598511e775a26aae1512a000dac5fde831628dadb98a2814066093e4a2b75",
    "handoff/evidence/recent/FAE-v0.47-delta/SHA256SUMS": "c3bff3d67fe05b72bbf7291cdb483ff20dffcfce21e7792ef48588aefbe8bcdd",
}


def load_tree() -> ModuleType:
    """Load the shared reader from its fixed path while Python runs in isolated mode."""
    path = Path(__file__).resolve().parents[1] / "checkout_scope" / "tree.py"
    spec = importlib.util.spec_from_file_location("checkout_scope_tree", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load the checkout reader: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tree = load_tree()


def base_argv(semgrep: str, rules_dir: Path, rule_dirs: tuple[str, ...] = RULE_DIRS) -> list[str]:
    """Build the scanner arguments shared by the checkout scan and scope tests."""
    command = [
        semgrep, "scan", "--metrics=off", "--disable-version-check", "--error", "--strict",
        "--no-rewrite-rule-ids", "--max-target-bytes=0",
    ]
    # The caller supplies one or two pinned config directories.
    for directory in rule_dirs:
        command.extend(("--config", str(rules_dir / directory)))
    return command


def nonblank(value: object) -> bool:
    """Return whether the value is a string with at least one non-whitespace character."""
    return isinstance(value, str) and bool(value.strip())


def exact_path(path: str) -> bool:
    """Accept only literal, relative paths without special path components."""
    parts = PurePosixPath(path)
    return FILE_PATH.fullmatch(path) is not None and parts.as_posix() == path and ".." not in parts.parts


def date_faults(entry: dict, today: dt.date, label: str) -> list[str]:
    """Check calendar dates, category duration and the active date range."""
    category = entry["category"]
    if category != "A" and category not in INTERVALS:
        return [f"{label}.category: expected A, B, C or D"]
    try:
        entered = dt.date.fromisoformat(entry["entered"])
        expires = dt.date.fromisoformat(entry["expires"])
    except ValueError:
        return [f"{label}: entered and expires must be YYYY-MM-DD calendar dates"]
    if (entered.isoformat(), expires.isoformat()) != (entry["entered"], entry["expires"]):
        return [f"{label}: entered and expires must be YYYY-MM-DD calendar dates"]
    faults = []
    if category == "A" and expires <= entered:
        faults.append(f"{label}.expires: category A requires a later date than entered")
    if category in INTERVALS and (expires - entered).days != INTERVALS[category]:
        faults.append(f"{label}.expires: category {category} requires {INTERVALS[category]} days")
    if entered > today:
        faults.append(f"{label}.entered: {entered} is after today {today}")
    if expires < today:
        faults.append(f"{label}.expires: expired on {expires} (today is {today})")
    return faults


def valid_rules(rules: object) -> bool:
    """Check that the list contains distinct, literal rule IDs within its size bound."""
    if not isinstance(rules, list) or not 1 <= len(rules) <= MAX_RULES:
        return False
    # The validated list contains at most MAX_RULES members.
    return all(isinstance(rule, str) and RULE_ID.fullmatch(rule) for rule in rules) and len(set(rules)) == len(rules)


def entry_faults(entry: object, label: str, today: dt.date, tracked: set[str], cwd: Path) -> list[str]:
    """Check the fields and tracked-file scope of one exception."""
    if not isinstance(entry, dict) or set(entry) != set(FIELDS):
        return [f"{label}: expected exactly path, rules, reason, category, entered and expires"]
    # FIELDS has six members. Rules has its own list validation.
    faults = [f"{label}.{key}: expected a non-blank string" for key in FIELDS if key != "rules" and not nonblank(entry[key])]
    if not valid_rules(entry["rules"]):
        faults.append(f"{label}.rules: expected 1 to {MAX_RULES} distinct literal rule IDs")
    if faults:
        return faults
    path = entry["path"]
    if not exact_path(path):
        return [f"{label}.path: expected one literal repository-relative file path"]
    file = cwd / path
    if path not in tracked or not file.is_file() or file.is_symlink():
        return [f"{label}.path: not a tracked regular file: {path}"]
    return date_faults(entry, today, label)


def scope_faults(entries: object, today: dt.date, tracked: set[str], cwd: Path) -> list[str]:
    """Check the exception list and reject repeated file paths."""
    if not isinstance(entries, list) or len(entries) > MAX_EXCEPTIONS:
        return [f"exceptions: expected a list of at most {MAX_EXCEPTIONS} entries"]
    faults = []
    paths = set()
    # The validated list contains at most MAX_EXCEPTIONS entries.
    for index, entry in enumerate(entries):
        label = f"exceptions[{index}]"
        entry_errors = entry_faults(entry, label, today, tracked, cwd)
        faults.extend(entry_errors)
        if not entry_errors:
            path = entry["path"]
            if path in paths:
                faults.append(f"{label}.path: repeated file: {path}")
            paths.add(path)
    return faults


def exception_entries(entries: object, today: dt.date, tracked: set[str], cwd: Path) -> list[dict]:
    """Validate all exception fields before applying any exemption."""
    if isinstance(entries, Path):
        entries = json.loads((cwd / entries).read_text(encoding="utf-8"))
    faults = scope_faults(entries, today, tracked, cwd)
    if faults:
        raise ValueError("\n::error::".join(faults))
    return entries


def exclude_args(paths: Iterable[str]) -> list[str]:
    """Anchor each validated exception path at the repository root."""
    arguments = []
    # The validated paths list contains at most MAX_EXCEPTIONS paths.
    for path in paths:
        arguments.extend(("--exclude", "/" + path))
    return arguments


def unlisted_inline_findings(results: list[dict], entries: list[dict]) -> list[dict]:
    """Return findings whose exact path and rule ID have no inline exception."""
    # The validated entries list contains at most MAX_EXCEPTIONS entries.
    rules_by_path = {entry["path"]: set(entry["rules"]) for entry in entries}
    # The comprehension visits at most len(results) findings.
    return [result for result in results if result["check_id"] not in rules_by_path.get(result["path"], ())]


def tracked_ignore_file(paths: list[str]) -> str | None:
    """Return the first tracked path named .semgrepignore, if present."""
    # The search checks at most len(paths) entries from the Git index.
    return next((path for path in paths if path.rsplit("/", 1)[-1] == ".semgrepignore"), None)


def missing_tracked_paths(tracked: Iterable[str], scanned: Iterable[str], exceptions: Iterable[str]) -> set[str]:
    """Return missing tracked paths outside the top-level tests and exact exceptions."""
    missing = set(tracked) - set(scanned) - set(exceptions)
    # The comprehension visits at most len(missing) paths.
    return {path for path in missing if path.split("/", 1)[0] != "tests"}


def semgrep_environment_ok(names: Iterable[str]) -> bool:
    """Refuse inherited Semgrep and Python import settings by name."""
    # The scan supplies at most len(os.environ) inherited names.
    variables = sorted(name for name in names if name.startswith("SEMGREP_") or name in tree.PYTHON_IMPORT_SETTINGS)
    # The loop visits at most len(variables) matching names.
    for name in variables:
        print(f"::error::Inherited Semgrep setting is forbidden: {name!r}")
    return not variables


def checkout_paths(cwd: Path) -> set[str]:
    """Verify index entries, checkout attributes and tracked ignore files."""
    entries = tree.tracked_entries(cwd)
    # The comprehension visits at most len(entries) index entries.
    paths = sorted({path for _, _, path in entries})
    faults = tree.tree_faults(entries, tree.filter_values(cwd, paths))
    if faults:
        # The reader returns at most len(paths) faults.
        raise ValueError("\n::error::".join(f"{path!r}: {fault}" for path, fault in faults.items()))
    ignored = tracked_ignore_file(paths)
    if ignored is not None:
        raise ValueError(f"Tracked .semgrepignore is forbidden: {ignored!r}")
    return set(paths)


def run_semgrep(
    arguments: list[str], report_path: Path, cwd: Path, git_env: dict[str, str], *, capture: bool = False,
) -> int:
    """Run Semgrep and write its JSON report with optional text capture."""
    # A literal executable lets the pinned rules verify the subprocess target.
    completed = subprocess.run(
        ["semgrep", arguments[0], f"--json-output={report_path}", *arguments[1:]], cwd=cwd,
        env=tree.scanner_environment(git_env), timeout=300, check=False, capture_output=capture,
    )
    return completed.returncode


def read_scan_report(report_path: Path, status: int) -> dict:
    """Require scanned paths, an empty errors list and consistent findings."""
    report = json.loads(report_path.read_text(encoding="utf-8"))
    paths = report.get("paths") if isinstance(report, dict) else None
    scanned = paths.get("scanned") if isinstance(paths, dict) else None
    # The comprehension visits at most len(scanned) reported paths.
    if not isinstance(scanned, list) or not all(isinstance(path, str) for path in scanned):
        raise ValueError(f"{report_path.name} must list paths.scanned")
    if report.get("errors") != []:
        raise ValueError(f"{report_path.name} must have an empty errors list")
    results = report.get("results")
    if not isinstance(results, list) or bool(results) != (status == 1):
        raise ValueError(f"{report_path.name} findings do not match Semgrep exit status {status}")
    return report


def coverage_ok(tracked: set[str], primary: dict, inline: dict, exclusions: list[str]) -> bool:
    """Report each path missing from either scan, up to MAX_MISSING_DIAGNOSTICS."""
    missing = missing_tracked_paths(tracked, primary["paths"]["scanned"], exclusions)
    missing.update(missing_tracked_paths(tracked, inline["paths"]["scanned"], exclusions))
    # Report at most MAX_MISSING_DIAGNOSTICS missing paths.
    for path in sorted(missing)[:MAX_MISSING_DIAGNOSTICS]:
        print(f"::error::Semgrep did not scan tracked path {path!r}")
    if missing:
        print(f"Semgrep missed {len(missing)} tracked path(s) across both reports.")
    return not missing


def inline_scope_ok(results: list[dict], entries: list[dict]) -> bool:
    """Require the disabled-suppression scan to match each declared path and rule."""
    unlisted = unlisted_inline_findings(results, entries)
    # Every unlisted result came from the inline report, so there are at most len(unlisted) diagnostics.
    for result in unlisted:
        location = f'{result["path"]}:{result["start"]["line"]}'
        print(f'::error::{location}: unlisted inline suppression for {result["check_id"]}')
    # The report supplies at most len(results) observed pairs.
    observed = {(result["path"], result["check_id"]) for result in results}
    # There are at most MAX_EXCEPTIONS entries with at most MAX_RULES rules each.
    declared = {(entry["path"], rule) for entry in entries for rule in entry["rules"]}
    stale = declared - observed
    # There are at most MAX_EXCEPTIONS times MAX_RULES stale declarations.
    for path, rule in sorted(stale):
        print(f"::error::{path}: unused inline suppression for {rule}")
    return not (unlisted or stale)


def reviewed_text(cwd: Path, path: str) -> bool:
    """Recognize the exact reviewed bytes of a known non-Python file."""
    digest = REVIEWED_SUFFIXLESS_TEXT.get(path)
    if digest is None:
        return False
    source = cwd / path
    if source.is_symlink() or not source.is_file():
        return False
    with source.open("rb") as stream:
        content = stream.read(MAX_REVIEWED_TEXT_BYTES + 1)
    return hashlib.sha256(content).hexdigest() == digest


def scan_suffixless_python(
    cwd: Path, tracked: set[str], rules_dir: Path, report_path: Path, git_env: dict[str, str],
) -> bool:
    """Force Python rules on suffixless targets and require a complete, clean report."""
    # The Git index supplies len(tracked) paths.
    targets = sorted(
        path for path in tracked if PurePosixPath(path).suffix in ("", ".") and not reviewed_text(cwd, path)
    )
    if not targets:
        return True
    _, *arguments = base_argv("semgrep", rules_dir, ("python",))
    arguments.extend(("--scan-unknown-extensions", "--disable-nosem", "--", *targets))
    status = run_semgrep(arguments, report_path, cwd, git_env, capture=True)
    if status not in (0, 1):
        print(f"::error::Semgrep suffixless Python scan exited {status}")
        return False
    report = read_scan_report(report_path, status)
    missing = set(targets) - set(report["paths"]["scanned"])
    # The explicit command contains at most len(targets) missing paths.
    for path in sorted(missing):
        print(f"::error::Semgrep Python rules did not scan suffixless path {path!r}")
    # The report supplies len(report["results"]) findings.
    for finding in report["results"]:
        print(f'::error::{finding["path"]!r}: suffixless Python finding {finding["check_id"]}')
    return not (missing or status)


def scan_checkout(rules_dir: Path, entries: object, inline_entries: object, *, cwd: Path | None = None) -> int:
    """Check checkout scope and findings with and without inline suppressions."""
    if not semgrep_environment_ok(os.environ):
        return 1
    cwd = cwd if cwd is not None else Path.cwd()
    tracked = checkout_paths(cwd)
    today = dt.date.today()
    exclusions = exception_entries(entries, today, tracked, cwd)
    inline_entries = exception_entries(inline_entries, today, tracked, cwd)
    # The validated exclusions list contains at most MAX_EXCEPTIONS entries.
    paths = [entry["path"] for entry in exclusions]
    _, *arguments = base_argv("semgrep", rules_dir)
    arguments.extend(exclude_args(paths))
    git_env = tree.git_environment()
    with tempfile.TemporaryDirectory() as temp:
        primary_path = Path(temp) / "primary.json"
        primary_status = run_semgrep(arguments, primary_path, cwd, git_env)
        if primary_status not in (0, 1):
            return primary_status
        primary = read_scan_report(primary_path, primary_status)
        inline_path = Path(temp) / "inline.json"
        status = run_semgrep([*arguments, "--disable-nosem"], inline_path, cwd, git_env, capture=True)
        if status not in (0, 1):
            print(f"::error::Semgrep scan with inline suppressions disabled exited {status}")
            return status
        inline = read_scan_report(inline_path, status)
        suffixless_ok = scan_suffixless_python(cwd, tracked, rules_dir, Path(temp) / "suffixless.json", git_env)
    complete = coverage_ok(tracked, primary, inline, paths)
    inline_ok = inline_scope_ok(inline["results"], inline_entries)
    if not (complete and inline_ok and suffixless_ok) or primary_status:
        return 1
    print(f"Semgrep scanned {len(primary['paths']['scanned'])} files.")
    return 0


def main() -> int:
    """Read the CI scan inputs and report any failure to verify the scan."""
    try:
        rules_dir = Path(os.environ["FAE_SEMGREP_RULES"])
        entries = Path(".config/semgrep/exceptions.json")
        inline_entries = Path(".config/semgrep/inline-exceptions.json")
        return scan_checkout(rules_dir.resolve(), entries, inline_entries)
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

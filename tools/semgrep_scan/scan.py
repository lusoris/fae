#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Scan the checkout with pinned Semgrep rules, including suffixless Python targets."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import stat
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
PYTHON_INTERPRETER = re.compile(r"python(?:3(?:\.[0-9]+)?)?")
PYTHON_FLAGS = re.compile(r"-[IBEsSuOqbdvP]+")
# CPython prints and exits on these before it reads any script (installed `python3 --help` lists them).
PYTHON_TERMINAL_OPTIONS = frozenset({
    "-V", "-VV", "--version", "-h", "-?", "--help", "--help-env", "--help-xoptions", "--help-all",
})
# A script word holding a dollar sign is a shell expansion, not a tracked path.
SHELL_EXPANSION = chr(0x24)
# LICENSE files contain licence text, and SHA256SUMS files list checksums.
# The dotfiles configure Clang-Tidy, editors, Git or agent rules. Makefile contains Make rules.
# The forced Python pass scans every unlisted suffixless path. A failure in that pass fails the job.
REVIEWED_SUFFIXLESS_TEXT = (
    ".agents/skills/adhd-format/LICENSE",
    ".agents/skills/caveman/LICENSE",
    ".agents/skills/social-text/LICENSE",
    ".clang-tidy",
    ".claude/skills/adhd-format/LICENSE",
    ".claude/skills/caveman/LICENSE",
    ".claude/skills/social-text/LICENSE",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    ".windsurfrules",
    "LICENSE",
    "Makefile",
    "handoff/evidence/recent/FAE-v0.43-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.44-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.45-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.46-delta/SHA256SUMS",
    "handoff/evidence/recent/FAE-v0.47-delta/SHA256SUMS",
)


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
    faults = [
        f"{label}.{key}: expected a non-blank string"
        for key in FIELDS if key != "rules" and not nonblank(entry[key])
    ]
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


def python_word(word: str) -> bool:
    """Recognize a Python interpreter by its final path component."""
    return PYTHON_INTERPRETER.fullmatch(word.rsplit("/", 1)[-1]) is not None


def python_script(arguments: list[str], location: str) -> str | None:
    """Read a script after supported interpreter options or an explicit options terminator.

    Before the first script word, a version or help option (`PYTHON_TERMINAL_OPTIONS`) makes
    CPython print and exit, so the result is None. After `--` every word is a script word,
    including `-V`. A combined short cluster such as `-IV` is not a listed option and raises
    (fail closed).
    """
    skip_argument = False
    options_ended = False
    # The invocation supplies at most len(arguments) words.
    for word in arguments:
        if skip_argument:
            skip_argument = False
        elif word and not word.strip(tree.SHELL_OPERATORS):
            break
        elif options_ended or not word.startswith("-"):
            return word.removeprefix("${GITHUB_WORKSPACE}/").removeprefix("$GITHUB_WORKSPACE/").removeprefix("./")
        elif word == "--":
            options_ended = True
        elif word in PYTHON_TERMINAL_OPTIONS or word in ("-m", "-c", "-"):
            break
        elif word in ("-W", "-X"):
            skip_argument = True
        elif not PYTHON_FLAGS.fullmatch(word):
            raise ValueError(f"{location}: unsupported Python option {word!r}")
    return None


def check_python_consumers(cwd: Path, tracked: set[str], suffixless: list[str]) -> None:
    """Require a .py suffix for tracked Python scripts that a consumer line runs.

    `tree.command_words` chooses the interpreter words to read: a workflow line outside every
    step's `run` value (for example a `name` value) is data and is skipped, and so are the
    plain-text arguments of a print-only command: the bare name `echo` or `printf`, in a
    consumer with no sign of redefining it and whose lines all tokenize, up to the line end
    or `;`, `&&`, `||` or `&` (not `|` or a redirection; see `tree.command_words`). Script
    words with a remaining dollar sign are skipped. An unreadable workflow raises the
    placement error to the caller.
    """
    forced = set(suffixless)
    # The reader yields at most one logical line per physical line across the tracked consumers.
    for consumer, number, line in tree.consumer_lines(cwd, tracked):
        if consumer == "Makefile" and line.startswith("\t"):
            line = line.lstrip().lstrip("@+-")
        words = tree.shell_words(line)
        location = f"{consumer}:{number}"
        # The lexer supplies at most len(line) shell words.
        for index, _ in tree.command_words(cwd, consumer, number, words, python_word):
            script = python_script(words[index + 1:], location)
            if script is not None and SHELL_EXPANSION not in script and script in tracked:
                if not script.endswith(".py") and script not in forced:
                    raise ValueError(f"{location}: give Python script {script!r} a .py suffix")


def check_python_shebangs(cwd: Path, entries: list[tree.Entry]) -> None:
    """Require executables with Python shebangs to have a .py suffix or no suffix."""
    # The Git index supplies len(entries) candidate paths.
    for mode, _, path in entries:
        if mode != "100755" or PurePosixPath(path).suffix in ("", ".", ".py"):
            continue
        source = cwd / path
        if not stat.S_ISREG(source.lstat().st_mode):
            raise ValueError(f"{path}: expected a tracked regular executable file")
        with source.open("rb") as stream:
            first = stream.readline()
        if not first.startswith(b"#!"):
            continue
        words = tree.shell_words(os.fsdecode(first[2:]))
        if not words:
            continue
        # An env shebang supplies at most len(words) candidate interpreter words.
        env_python = words[0].rsplit("/", 1)[-1] == "env" and any(python_word(word) for word in words[1:])
        if python_word(words[0]) or env_python:
            raise ValueError(f"{path}:1: give Python script {path!r} a .py suffix")


def checkout_paths(cwd: Path) -> tuple[set[str], list[str]]:
    """Verify checkout scope and return the tracked paths and forced Python targets."""
    entries = tree.tracked_entries(cwd)
    # The comprehension visits at most len(entries) index entries.
    paths = sorted({path for _, _, path in entries})
    faults = tree.tree_faults(entries, tree.attribute_faults(cwd, paths))
    if faults:
        # The reader returns at most len(paths) faults.
        raise ValueError("\n::error::".join(f"{path!r}: {fault}" for path, fault in faults.items()))
    ignored = tracked_ignore_file(paths)
    if ignored is not None:
        raise ValueError(f"Tracked .semgrepignore is forbidden: {ignored!r}")
    tracked = set(paths)
    suffixless = suffixless_targets(cwd, tracked)
    check_python_consumers(cwd, tracked, suffixless)
    check_python_shebangs(cwd, entries)
    return tracked, suffixless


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


def suffixless_targets(cwd: Path, tracked: set[str]) -> list[str]:
    """Select unreviewed suffixless paths and require every reviewed path to be a tracked regular file."""
    # The exemption tuple contains len(REVIEWED_SUFFIXLESS_TEXT) reviewed paths.
    for path in REVIEWED_SUFFIXLESS_TEXT:
        source = cwd / path
        if path not in tracked or source.is_symlink() or not source.is_file():
            raise ValueError(f"{path!r}: stale suffixless exemption, expected a regular tracked file")
    # The Git index supplies len(tracked) paths.
    return [
        path for path in sorted(tracked - set(REVIEWED_SUFFIXLESS_TEXT))
        if PurePosixPath(path).suffix in ("", ".")
    ]


def failed_suffixless_targets(report_path: Path, targets: list[str]) -> tuple[set[str], set[str]] | None:
    """Read a failed scan report; return None when it is unreadable, malformed or lacks `paths.scanned`.

    Otherwise return `(errored, unscanned)`: the targets named by an `errors` entry with a string
    `path`, and the targets absent from `paths.scanned` that no such entry names.
    """
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(report, dict):
        return None
    paths = report.get("paths")
    scanned = paths.get("scanned") if isinstance(paths, dict) else None
    if not isinstance(scanned, list):
        return None
    errors = report.get("errors")
    errored: set[str] = set()
    if isinstance(errors, list):
        # The report supplies at most len(errors) error entries.
        errored = {error["path"] for error in errors if isinstance(error, dict) and isinstance(error.get("path"), str)}
    errored.intersection_update(targets)
    # The report supplies at most len(scanned) path values.
    unscanned = set(targets) - {path for path in scanned if isinstance(path, str)} - errored
    return errored, unscanned


def scan_suffixless_python(
    cwd: Path, targets: list[str], rules_dir: Path, report_path: Path, git_env: dict[str, str],
) -> bool:
    """Force Python rules on suffixless targets and require a complete, clean report.

    A status other than 0 or 1 prints the status line first. Then it prints either one line for an
    unreadable or malformed report, or the rename advice per target named by an error and the
    did-not-scan line per other unscanned target, and returns False.
    """
    if not targets:
        return True
    _, *arguments = base_argv("semgrep", rules_dir, ("python",))
    arguments.extend(("--scan-unknown-extensions", "--disable-nosem", "--", *targets))
    status = run_semgrep(arguments, report_path, cwd, git_env, capture=True)
    if status not in (0, 1):
        print(f"::error::Semgrep suffixless Python scan exited {status}")
        outcome = failed_suffixless_targets(report_path, targets)
        if outcome is None:
            print("::error::Semgrep suffixless Python scan report is missing or unreadable")
            return False
        errored, unscanned = outcome
        # The report can name at most len(targets) distinct errored targets.
        for path in sorted(errored):
            print(f"::error::Suffixless path {path!r} failed the forced Python scan. "
                  "Use a file suffix or add a reviewed entry in REVIEWED_SUFFIXLESS_TEXT.")
        # At most len(targets) targets are unscanned.
        for path in sorted(unscanned):
            print(f"::error::Semgrep Python rules did not scan suffixless path {path!r}")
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
    tracked, suffixless = checkout_paths(cwd)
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
        suffixless_ok = scan_suffixless_python(cwd, suffixless, rules_dir, Path(temp) / "suffixless.json", git_env)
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

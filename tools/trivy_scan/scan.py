#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check Trivy's secret coverage and pip targets, then report HIGH and CRITICAL findings.

The small-file exemption requires both the stage-0 index blob, with replace
refs ignored, and the working file to be under 10 bytes. Trivy scans the working
tree, so it reads dirty working files as they stand.

Secret rule accuracy, vulnerability database completeness, individual dependency
parsing and the scope of other package analyzers are outside these checks.
"""

from __future__ import annotations

import importlib.util
import json
import os
import posixpath
import re
import stat
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath
from types import ModuleType

DISABLED_ALLOW_RULES = (
    "dist-info", "tests", "examples", "vendor", "usr-dirs", "locale-dir", "markdown",
    "node.js", "golang", "python", "rubygems", "wordpress", "anaconda-log",
)
SECRET_CONFIG_NAME = "fae-trivy-secret.yaml"
PIP_LOCK_NAMES = ("requirements-test.txt",)
PIP_LOCK_OPTIONS = ("--requirement", "--constraint")
PIP_SCRIPT_OPTION = "--requirements-from-script"
# pip install's short options from its parser: flags, then options that take a value.
PIP_INSTALL_SHORT_FLAGS = frozenset("hvVqUI")
PIP_INSTALL_SHORT_VALUES = frozenset("ifcreCt")
PIP_GLOBAL_VALUES = frozenset({
    "--python", "--log", "--keyring-provider", "--proxy", "--retries", "--timeout", "--exists-action",
    "--trusted-host", "--cert", "--client-cert", "--cache-dir", "--use-feature", "--use-deprecated", "--resume-retries",
})
PIP_GLOBAL_FLAGS = frozenset({
    "--debug", "--isolated", "--require-virtualenv", "--verbose", "--quiet", "--no-input",
    "--no-proxy-env", "--no-cache-dir", "--disable-pip-version-check", "--no-color",
})
# pip prints and exits before any subcommand runs: parse_command exits on -V/--version,
# and -h/--help is an optparse help action.
PIP_TERMINAL_OPTIONS = frozenset({"-V", "--version", "-h", "--help"})
# pip install's long options other than the lock options, from pip 26.3's install parser (`commands/install.py`,
# `cli/cmdoptions.py`), aliases and the general options pip also accepts after the subcommand included.
PIP_INSTALL_LONG_VALUES = PIP_GLOBAL_VALUES | {
    "--build-constraint", "--editable", "--target", "--platform", "--python-version", "--implementation", "--abi",
    "--root", "--prefix", "--src", "--source", "--source-dir", "--source-directory", "--upgrade-strategy",
    "--config-settings", "--progress-bar", "--root-user-action", "--report", "--group", "--all-releases",
    "--only-final", "--no-binary", "--only-binary", "--index-url", "--pypi-url", "--extra-index-url",
    "--refresh-package", "--find-links", "--uploaded-prior-to", "--log-file", "--local-log", "--default-timeout",
}
PIP_INSTALL_LONG_FLAGS = PIP_GLOBAL_FLAGS | {
    "--no-deps", "--no-dependencies", "--only-deps", "--only-dependencies", "--dry-run", "--user", "--no-user",
    "--upgrade", "--force-reinstall", "--ignore-installed", "--ignore-requires-python", "--no-build-isolation",
    "--use-pep517", "--check-build-dependencies", "--break-system-packages", "--compile", "--no-compile",
    "--no-warn-script-location", "--no-warn-conflicts", "--require-hashes", "--no-require-hashes", "--no-clean",
    "--pre", "--prefer-binary", "--no-index", "--help", "--require-venv", "--no-python-version-warning",
}
TRIVY_ERROR_LOG = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?"
    r"(?:[Zz]|[+-][0-9]{2}:[0-9]{2})\t(?:ERROR|FATAL)\t.+"
)
URL_USERINFO = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s?#]*@")
TRIVY_LOG_LINES = 5
TRIVY_LOG_WIDTH = 300
BINARY_PATHS = ("handoff/registries/research.sqlite3",)
COVERAGE_RULE = "fae-coverage"
MIN_SECRET_BYTES = 10
MAX_FAULT_LINES = 50
TRIVY_TIMEOUT = 120
Finding = tuple[str, str, str, str]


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


def coverage_faults(
    tracked: set[str], sizes: dict[str, int], targets: set[str], binary_paths: tuple[str, ...],
) -> list[str]:
    """Return unscanned paths and obsolete binary exemptions in path order."""
    binaries = set(binary_paths)
    # At most len(tracked) paths are absent from targets and binaries.
    missing = {path for path in tracked - targets - binaries if sizes.get(path, MIN_SECRET_BYTES) >= MIN_SECRET_BYTES}
    return sorted(missing | (binaries - tracked) | (binaries & targets))


def lock_faults(tracked: set[str], pip_targets: set[str]) -> list[str]:
    """Return unlisted requirements filenames and expected locks missing from the pip report."""
    expected_names = {"requirements.txt", *PIP_LOCK_NAMES}
    faults = []
    # The Git index supplies len(tracked) paths.
    for path in sorted(tracked):
        name = path.rsplit("/", 1)[-1]
        if name in expected_names:
            if path not in pip_targets:
                faults.append(path)
        elif name.startswith("requirements") and name.endswith(".txt"):
            faults.append(path)
    return faults


def long_value_option(word: str) -> bool:
    """Resolve one long option other than a lock option as optparse does; True when the next word is its value.

    An exact name wins, else the one listed name it is a prefix of. An unlisted or ambiguous name raises,
    as pip refuses it; an option with an `=` value takes no further word.
    """
    name, equals, _ = word.partition("=")
    if name == "--":
        return False
    options = PIP_INSTALL_LONG_VALUES | PIP_INSTALL_LONG_FLAGS
    # The table holds len(options) option names.
    matches = [name] if name in options else [option for option in options if option.startswith(name)]
    if len(matches) != 1:
        raise ValueError(f"unsupported pip install option {word!r}")
    return matches[0] in PIP_INSTALL_LONG_VALUES and not equals


def long_lock_option(word: str) -> tuple[str | None, bool]:
    """Read one pip install long option as optparse does: (its `=` lock path or None, next word is a lock path).

    optparse accepts any unambiguous prefix of a long option, so a name of at least three characters that
    is a prefix of `--requirement` or `--constraint` counts as that option; pip itself refuses an ambiguous
    prefix such as `--re`, so reading one as a lock option can only add a path. A name longer than
    `--requirement` that is a prefix of `--requirements-from-script` raises, because pip would then install
    a script's dependencies. Any other name, such as `--requirementx`, is not a lock option.
    """
    name, equals, value = word.partition("=")
    if len(name) > len(PIP_LOCK_OPTIONS[0]) and PIP_SCRIPT_OPTION.startswith(name):
        raise ValueError(f"unsupported pip install option {word!r}")
    if len(name) < 3 or not any(option.startswith(name) for option in PIP_LOCK_OPTIONS):
        return None, False
    return (value if equals else None), not equals


def short_cluster_lock(word: str) -> tuple[str | None, bool]:
    """Read one pip install short option cluster as optparse does: (attached lock path or None, next word is one).

    Letters in `PIP_INSTALL_SHORT_FLAGS` take no value. The first letter in `PIP_INSTALL_SHORT_VALUES` takes the
    rest of the word, or the next word when nothing follows; only `r` and `c` name a lock, and
    `short_cluster_value` reports the next word taken by any other letter. An attached path keeps a leading `=`,
    as optparse keeps it (`-c=x` reads the file `=x`). Any other letter raises.
    """
    # The cluster holds len(word) - 1 option letters.
    for index, letter in enumerate(word[1:], start=2):
        if letter in PIP_INSTALL_SHORT_FLAGS:
            continue
        if letter not in PIP_INSTALL_SHORT_VALUES:
            raise ValueError(f"unsupported pip install option {word!r}")
        rest = word[index:]
        if letter not in ("r", "c"):
            return None, False
        return (rest or None), not rest
    return None, False


def short_cluster_value(word: str) -> bool:
    """True when a short option cluster ends in a value letter other than `r` or `c`, which takes the next word."""
    letters = word[1:].lstrip("".join(PIP_INSTALL_SHORT_FLAGS))
    return letters[:1] in PIP_INSTALL_SHORT_VALUES - {"r", "c"} and len(letters) == 1


def pip_lock_arguments(arguments: list[str]) -> Iterator[str]:
    """Yield the lock paths pip install reads from its argument words, parsed as optparse parses them.

    `long_lock_option` reads `--requirement`, `--constraint` and their prefixes, which take the next word or
    an `=` value; `short_cluster_lock` reads short clusters such as `-Ur` or `-qrlock.txt` and raises on a
    letter outside pip's install options. The separate value of every other value option is skipped, as
    optparse skips it (`long_value_option`, `short_cluster_value`), so a value such as `-Ur` is never read as
    an option; an unlisted or ambiguous long option raises. A lock option with no word after it yields "".
    """
    takes_path = takes_value = False
    # Each invocation supplies at most len(arguments) argument words.
    for word in arguments:
        if takes_path or takes_value:
            if takes_path:
                yield word
            takes_path = takes_value = False
            continue
        if word and not word.strip(tree.SHELL_OPERATORS):
            break
        attached = None
        if word.startswith("--"):
            attached, takes_path = long_lock_option(word)
            takes_value = attached is None and not takes_path and long_value_option(word)
        elif word.startswith("-") and len(word) > 1:
            attached, takes_path = short_cluster_lock(word)
            takes_value = short_cluster_value(word)
        if attached is not None:
            yield attached
    if takes_path:
        yield ""


def pip_install_arguments(arguments: list[str]) -> list[str]:
    """Skip allow-listed pip global options, refuse unknown options and return arguments only for install.

    Before the subcommand, a version or help option (`PIP_TERMINAL_OPTIONS`) makes pip print and
    exit, so no install runs and the result is empty. Any other unlisted option raises.
    """
    takes_value = False
    # Each iteration consumes one of the invocation's len(arguments) words.
    for index, word in enumerate(arguments):
        if word and not word.strip(tree.SHELL_OPERATORS):
            break
        if takes_value:
            takes_value = False
        elif not word.startswith("-"):
            return arguments[index + 1:] if word == "install" else []
        else:
            option, equals, _ = word.partition("=")
            if word in PIP_TERMINAL_OPTIONS:
                return []
            if option in PIP_GLOBAL_VALUES:
                takes_value = not equals
            elif word not in PIP_GLOBAL_FLAGS and not re.fullmatch(r"-[vq]+", word):
                raise ValueError(f"unsupported pip option {word!r} before the subcommand")
    return []


def check_consumer_locks(
    root: Path, consumer: str, number: int, paths: list[str], covered: set[str],
) -> bool:
    """Resolve lock arguments within the checkout and report each path absent from pip coverage."""
    if not paths:
        return True
    directory = "."
    if tree.is_workflow(PurePosixPath(consumer)):
        directory = tree.workflow_working_directory(root, consumer, number)
    ok = True
    # The invocation supplies len(paths) lock arguments.
    for path in paths:
        try:
            if not path:
                raise ValueError("the requirement or constraint option needs a path")
            resolved = tree.repository_path(posixpath.join(directory, path))
        except ValueError as exc:
            error(f"{consumer}:{number}: pip lock {path!r}: {exc}")
            ok = False
            continue
        if resolved not in covered:
            error(f"{consumer}:{number}: pip lock {resolved!r} must be tracked and reported as a pip target")
            ok = False
    return ok


def is_pip_word(word: str) -> bool:
    """Recognize pip or pip3 by the final path component."""
    return word.rsplit("/", 1)[-1] in ("pip", "pip3")


def consumer_locks_ok(root: Path, tracked: set[str], pip_targets: set[str]) -> bool:
    """Require a tracked pip target for every lock a consumer line installs, ignoring cd commands.

    A lock path resolves from the workflow step's effective directory, or from the root for
    the Makefile, lefthook.yml and shell scripts. `tree.command_words` chooses the pip words
    to read: a workflow line that names pip outside every step's `run` value (for example an
    `env`, `with` or `name` value) is data, not an install, and is skipped, and so are the
    plain-text arguments of a print-only command: the bare name `echo` or `printf`, in a
    consumer with no sign of redefining it and whose lines all tokenize, up to the line end
    or `;`, `&&`, `||` or `&` (not `|` or a redirection; see `tree.command_words`). A line
    inside a `run` value keeps its working-directory resolution and lock coverage checks. A
    command held in an env value and expanded in `run` (for example `run: $CMD`) is not
    traced, like every other shell expansion. A workflow whose structure cannot be read still
    fails closed and reports `consumer:number`.
    """
    ok = True
    covered = tracked & pip_targets
    # The reader yields at most one logical line per physical line across the tracked consumers.
    for consumer, number, line in tree.consumer_lines(root, tracked):
        if consumer == "Makefile" and line.startswith("\t"):
            line = line.lstrip().lstrip("@+-")
        words = tree.shell_words(line)
        try:
            pairs = tree.command_words(root, consumer, number, words, is_pip_word)
            # The logical line supplies len(words) words that could name pip.
            for index, _ in pairs:
                paths = list(pip_lock_arguments(pip_install_arguments(words[index + 1:])))
                if not check_consumer_locks(root, consumer, number, paths, covered):
                    ok = False
        except ValueError as exc:
            error(f"{consumer}:{number}: {exc}")
            ok = False
    return ok


def trivy_overrides(environment: Mapping[str, str]) -> list[str]:
    """Return only the names of inherited Trivy option variables."""
    # The comprehension visits len(environment) variable names.
    return sorted(name for name in environment if name.startswith("TRIVY_"))


def trivy_environment_ok(environment: Mapping[str, str]) -> bool:
    """Report inherited Trivy and Python import settings by name."""
    import_settings = tree.PYTHON_IMPORT_SETTINGS.intersection(environment)
    # PYTHON_IMPORT_SETTINGS contains three variable names.
    for name in sorted(import_settings):
        error(f"remove inherited Python import setting {name}")
    overrides = trivy_overrides(environment)
    # There are len(overrides) offending environment names.
    for name in overrides:
        error(f"remove inherited Trivy option {name}")
    return not (import_settings or overrides)


def tracked_paths(root: Path, git_env: dict[str, str] | None = None) -> set[str] | None:
    """Return tracked paths or report unsupported index entries and checkout attributes."""
    entries = tree.tracked_entries(root, env=git_env)
    # The comprehension visits at most len(entries) index entries.
    paths = {path for _, _, path in entries}
    if not paths:
        raise ValueError("Git index contains no tracked paths")
    faults = tree.tree_faults(entries, tree.attribute_faults(root, sorted(paths), env=git_env))
    if faults:
        # The reader returns at most len(paths) faults.
        for path, fault in sorted(faults.items()):
            error(f"{path}: {fault}")
        return None
    return paths


def tracked_sizes(root: Path, tracked: set[str], git_env: dict[str, str] | None = None) -> dict[str, int]:
    """Read each stage-0 index blob size with replace refs ignored and keep the larger of blob and working file.

    Raise ValueError naming the path for a missing object, a non-blob, an unparsable or unterminated record,
    a size with more than 20 digits, a record count mismatch, or a non-regular working file.
    """
    if not tracked:
        return {}
    paths = sorted(tracked)
    # The batch requests one stage-0 blob for each of the len(paths) paths.
    data = os.fsencode("".join(f":0:{path}\0" for path in paths))
    completed = subprocess.run(
        ["git", "--no-replace-objects", "cat-file", "--batch-check=%(objecttype) %(objectsize)", "-Z"],
        cwd=root, input=data, env=tree.git_environment() if git_env is None else git_env,
        capture_output=True, timeout=30, check=True,
    )
    *records, trailing = completed.stdout.split(b"\0")
    if trailing or len(records) != len(paths):
        path = paths[min(len(records), len(paths) - 1)]
        raise ValueError(f"{path}: expected one NUL-terminated Git index record per tracked path")
    sizes = {}
    # The batch has one record for each of the len(paths) paths.
    for path, record in zip(paths, records):
        match = re.fullmatch(rb"blob ([0-9]{1,20})", record)
        if match is None:
            raise ValueError(f"{path}: expected a Git index blob size")
        blob_size = int(match[1])
        info = (root / path).lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{path}: expected a tracked regular file")
        sizes[path] = max(blob_size, info.st_size)
    return sizes


def secret_config(*, coverage: bool) -> str:
    """Disable Trivy's path allow rules and optionally add the coverage canary."""
    # DISABLED_ALLOW_RULES contains the 13 rules shipped by Trivy 0.76.2.
    yaml = "disable-allow-rules:\n" + "".join(f"  - {rule}\n" for rule in DISABLED_ALLOW_RULES)
    if coverage:
        yaml += (
            f"rules:\n  - id: {COVERAGE_RULE}\n    category: general\n"
            "    title: coverage canary\n    severity: CRITICAL\n    regex: '\\A[\\s\\S]'\n"
        )
    return yaml


def run_trivy(
    root: Path, cache: Path, config: Path, scanners: str, *, coverage: bool = False,
    git_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run Trivy without checkout configuration, cached results, or database updates."""
    # PIP_LOCK_NAMES contains the extra pip lock basenames, currently one.
    lock_names = "|".join(re.escape(name) for name in PIP_LOCK_NAMES)
    args = [
        "fs", "--scanners", scanners, "--format", "json",
        "--cache-dir", str(cache), "--cache-backend", "memory",
        "--config", "", "--ignorefile", "", "--secret-config", str(config),
        "--skip-version-check", "--no-progress", "--skip-db-update", "--skip-java-db-update",
        "--offline-scan", "--disable-telemetry", "--file-patterns", rf"pip:(^|/)({lock_names})\z",
    ]
    if not coverage:
        args.extend(("--severity", "HIGH,CRITICAL", "--exit-code", "1"))
    # A literal executable lets the pinned rules verify the subprocess target.
    return subprocess.run(
        ["trivy", *args, "."], cwd=root, env=tree.scanner_environment(git_env),
        capture_output=True, check=False, timeout=TRIVY_TIMEOUT,
    )


def trivy_failure(message: str, stderr: bytes | None) -> ValueError:
    """Append the last five RFC 3339 ERROR or FATAL log lines from stderr to the message.

    In each line, URL user information becomes `***`, a character outside printable ASCII
    becomes `?`, and the line is cut at 300 characters. A count of the omitted earlier lines
    follows when there were more than five.
    """
    lines = (stderr or b"").decode("utf-8", errors="replace").split("\n")
    # The captured stderr contains len(lines) newline-delimited lines.
    severe = [line for line in lines if TRIVY_ERROR_LOG.fullmatch(line)]
    excerpt = []
    # The slice contains at most TRIVY_LOG_LINES severe log lines.
    for line in severe[-TRIVY_LOG_LINES:]:
        redacted = URL_USERINFO.sub(r"\1***@", line)
        # The slice contains at most TRIVY_LOG_WIDTH characters.
        excerpt.append(
            "".join(character if " " <= character <= "~" else "?" for character in redacted[:TRIVY_LOG_WIDTH]),
        )
    omitted = len(severe) - len(excerpt)
    if omitted:
        excerpt.append(f"({omitted} earlier lines omitted)")
    return ValueError(message + ": " + "\n".join(excerpt) if excerpt else message)


def report_results(completed: subprocess.CompletedProcess[bytes], *, coverage: bool) -> list[dict]:
    """Require a filesystem report from a successful scan or a scan with findings."""
    label = "coverage" if coverage else "findings"
    if completed.returncode not in ((0,) if coverage else (0, 1)):
        raise trivy_failure(f"Trivy {label} scan exited {completed.returncode}", completed.stderr)
    try:
        report = json.loads(completed.stdout)
    except ValueError as exc:
        message = f"Trivy {label} scan exited {completed.returncode} without a valid JSON report"
        raise trivy_failure(message, completed.stderr) from exc
    # Trivy reports a local filesystem scan as a repository when it finds a Git HEAD.
    if (
        not isinstance(report, dict) or report.get("SchemaVersion") != 2
        or report.get("ArtifactType") not in ("filesystem", "repository")
        or report.get("ArtifactName") != "."
    ):
        raise ValueError(f"Trivy {label} scan did not return a v2 report for the checkout")
    results = report.get("Results", [])
    if not isinstance(results, list):
        raise ValueError(f"Trivy {label} report has an invalid Results field")
    # The JSON report supplies len(results) target rows.
    for row in results:
        if not isinstance(row, dict) or not isinstance(row.get("Target"), str) or not row["Target"]:
            raise ValueError(f"Trivy {label} report contains a target without a path")
    return results


def report_findings(results: list[dict]) -> list[Finding]:
    """Extract paths, IDs, severities and finding types from the Trivy report."""
    findings = []
    # The validated report supplies len(results) rows.
    for row in results:
        # Trivy reports two finding types for the selected scanners.
        for field, id_field in (("Secrets", "RuleID"), ("Vulnerabilities", "VulnerabilityID")):
            entries = row.get(field, [])
            if not isinstance(entries, list):
                raise ValueError(f"Trivy report has an invalid {field} field")
            # The report supplies len(entries) findings for this target and type.
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get(id_field), str) or not entry[id_field]:
                    raise ValueError(f"Trivy report contains a {field} finding without an ID")
                severity = entry.get("Severity")
                if severity not in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"):
                    raise ValueError(f"Trivy report contains a {field} finding without a valid severity")
                findings.append((row["Target"], entry[id_field], severity, field))
    return findings


def coverage_targets(
    root: Path, cache: Path, config: Path, git_env: dict[str, str] | None,
) -> tuple[set[str], set[tuple[str, str, str]]]:
    """Return the canary targets and report any HIGH or CRITICAL secrets."""
    config.write_text(secret_config(coverage=True), encoding="utf-8")
    run = run_trivy(root, cache, config, "secret", coverage=True, git_env=git_env)
    findings = report_findings(report_results(run, coverage=True))
    targets = set()
    secrets = set()
    # The secret-only report contains len(findings) canary and real findings.
    for path, rule, severity, kind in findings:
        if kind == "Secrets" and rule == COVERAGE_RULE and severity == "CRITICAL":
            targets.add(path)
        elif kind == "Secrets" and severity in ("HIGH", "CRITICAL"):
            secrets.add((path, rule, severity))
    # There are at most len(findings) distinct secret diagnostics.
    for path, rule, severity in sorted(secrets):
        error(f"{path}: {rule} ({severity})")
    return targets, secrets


def validate_finding_status(status: int, findings: list[Finding]) -> None:
    """Distinguish a successful or finding-bearing report from a scanner failure."""
    if status != int(bool(findings)):
        raise ValueError(f"Trivy findings do not match exit status {status}")


def error(message: str) -> None:
    """Emit one GitHub Actions annotation without interpreting control sequences in paths."""
    print("::error::" + message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A"))


def report_faults(faults: list[str], reason: str) -> None:
    """Report each affected path up to the annotation limit, followed by the total."""
    # The slice contains at most MAX_FAULT_LINES paths.
    for path in faults[:MAX_FAULT_LINES]:
        error(f"{path}: {reason}")
    print(f"Trivy scope faults: {len(faults)} (showing at most {MAX_FAULT_LINES})")


def scan_checkout(root: Path, cache: Path, scanners: str, git_env: dict[str, str] | None) -> int:
    """Check coverage and findings using the same secret configuration path."""
    tracked = tracked_paths(root, git_env)
    if tracked is None:
        return 1
    sizes = tracked_sizes(root, tracked, git_env)
    with tempfile.TemporaryDirectory() as temp_dir:
        config = Path(temp_dir) / SECRET_CONFIG_NAME
        targets, coverage_secrets = coverage_targets(root, cache, config, git_env)
        faults = coverage_faults(tracked, sizes, targets, BINARY_PATHS)
        if faults:
            report_faults(faults, "missing secret coverage or stale binary exemption")
            return 1
        config.write_text(secret_config(coverage=False), encoding="utf-8")
        run = run_trivy(root, cache, config, scanners, git_env=git_env)
    results = report_results(run, coverage=False)
    findings = report_findings(results)
    validate_finding_status(run.returncode, findings)
    # The report supplies len(results) rows that can identify pip targets.
    pip_targets = {row["Target"] for row in results if row.get("Class") == "lang-pkgs" and row.get("Type") == "pip"}
    faults = lock_faults(tracked, pip_targets)
    if faults:
        report_faults(faults, "unlisted pip lock name or missing pip coverage")
    consumed_locks_ok = consumer_locks_ok(root, tracked, pip_targets)
    # The report supplies len(findings) findings to annotate.
    for path, rule, severity, kind in sorted(findings):
        if kind != "Secrets" or (path, rule, severity) not in coverage_secrets:
            error(f"{path}: {rule} ({severity})")
    if faults or not consumed_locks_ok or findings or coverage_secrets:
        return 1
    print(
        f"Trivy scope: {len(tracked)} tracked paths, {len(targets)} coverage targets, "
        f"{len(tracked - targets)} exempt paths"
    )
    return 0


def main(root: Path | None = None, *, scanners: str = "vuln,secret", git_env: dict[str, str] | None = None) -> int:
    """Reject inherited overrides before using the configured cache and scanner."""
    if not trivy_environment_ok(os.environ):
        return 1
    cache = os.environ.get("FAE_TRIVY_CACHE")
    if not cache:
        error("FAE_TRIVY_CACHE must name a cache directory")
        return 1
    try:
        return scan_checkout(root or Path.cwd(), Path(cache).resolve(), scanners, git_env)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

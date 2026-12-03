#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check Trivy's secret coverage and pip targets, then report HIGH and CRITICAL findings.

Secret rule accuracy, vulnerability database completeness, individual dependency
parsing and the scope of other package analyzers are outside these checks.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

DISABLED_ALLOW_RULES = (
    "dist-info", "tests", "examples", "vendor", "usr-dirs", "locale-dir", "markdown",
    "node.js", "golang", "python", "rubygems", "wordpress", "anaconda-log",
)
SECRET_CONFIG_NAME = "fae-trivy-secret.yaml"
PIP_LOCK_NAMES = ("requirements-test.txt",)
BINARY_PATHS = ("handoff/registries/research.sqlite3",)
COVERAGE_RULE = "fae-coverage"
MIN_SECRET_BYTES = 10
MAX_FAULT_LINES = 50
GIT_TIMEOUT = 30
TRIVY_TIMEOUT = 120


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


def trivy_overrides(environment: Mapping[str, str]) -> list[str]:
    """Return only the names of inherited Trivy option variables."""
    # The comprehension visits len(environment) variable names.
    return sorted(name for name in environment if name.startswith("TRIVY_"))


def tracked_paths(root: Path, git_env: dict[str, str] | None = None) -> set[str]:
    """Read the Git index for the checkout, with optional isolation for test fixtures."""
    if git_env is None:
        # The comprehension visits len(os.environ) inherited variables.
        git_env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    completed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, env=git_env, capture_output=True, check=True, timeout=GIT_TIMEOUT,
    )
    paths = set(os.fsdecode(completed.stdout).split("\0")) - {""}
    if not paths:
        raise ValueError("Git index contains no tracked paths")
    return paths


def tracked_sizes(root: Path, tracked: set[str]) -> dict[str, int]:
    """Require a regular file at each tracked path and record its size."""
    sizes = {}
    # The Git index supplies len(tracked) paths.
    for path in sorted(tracked):
        info = (root / path).lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{path}: expected a tracked regular file")
        sizes[path] = info.st_size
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
) -> subprocess.CompletedProcess[bytes]:
    """Run Trivy without checkout configuration, cached results, or database updates."""
    # PIP_LOCK_NAMES contains the extra pip lock basenames, currently one.
    lock_names = "|".join(re.escape(name) for name in PIP_LOCK_NAMES)
    args = [
        "trivy", "fs", "--scanners", scanners, "--format", "json",
        "--cache-dir", str(cache), "--cache-backend", "memory",
        "--config", "", "--ignorefile", "", "--secret-config", str(config),
        "--skip-version-check", "--no-progress", "--skip-db-update", "--skip-java-db-update",
        "--offline-scan", "--disable-telemetry", "--file-patterns", rf"pip:(^|/)({lock_names})\z",
    ]
    if not coverage:
        args.extend(("--severity", "HIGH,CRITICAL", "--exit-code", "1"))
    return subprocess.run([*args, "."], cwd=root, capture_output=True, check=False, timeout=TRIVY_TIMEOUT)


def report_results(completed: subprocess.CompletedProcess[bytes], *, coverage: bool) -> list[dict]:
    """Require a filesystem report from a successful scan or a scan with findings."""
    label = "coverage" if coverage else "findings"
    if completed.returncode not in ((0,) if coverage else (0, 1)):
        raise ValueError(f"Trivy {label} scan exited {completed.returncode}")
    try:
        report = json.loads(completed.stdout)
    except ValueError as exc:
        raise ValueError(f"Trivy {label} scan exited {completed.returncode} without a valid JSON report") from exc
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


def report_findings(results: list[dict]) -> list[tuple[str, str, str]]:
    """Extract only paths, IDs and severities from the Trivy report."""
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
                findings.append((row["Target"], entry[id_field], severity))
    return findings


def coverage_targets(root: Path, cache: Path, config: Path) -> set[str]:
    """Return the targets that matched the canary in the coverage scan."""
    config.write_text(secret_config(coverage=True), encoding="utf-8")
    run = run_trivy(root, cache, config, "secret", coverage=True)
    findings = report_findings(report_results(run, coverage=True))
    # The list contains len(findings) findings from the secret-only scan.
    return {path for path, rule, _ in findings if rule == COVERAGE_RULE}


def validate_finding_status(status: int, findings: list[tuple[str, str, str]]) -> None:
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
    sizes = tracked_sizes(root, tracked)
    with tempfile.TemporaryDirectory() as temp_dir:
        config = Path(temp_dir) / SECRET_CONFIG_NAME
        targets = coverage_targets(root, cache, config)
        faults = coverage_faults(tracked, sizes, targets, BINARY_PATHS)
        if faults:
            report_faults(faults, "missing secret coverage or stale binary exemption")
            return 1
        config.write_text(secret_config(coverage=False), encoding="utf-8")
        run = run_trivy(root, cache, config, scanners)
    results = report_results(run, coverage=False)
    findings = report_findings(results)
    validate_finding_status(run.returncode, findings)
    # The report supplies len(results) rows that can identify pip targets.
    pip_targets = {row["Target"] for row in results if row.get("Class") == "lang-pkgs" and row.get("Type") == "pip"}
    faults = lock_faults(tracked, pip_targets)
    if faults:
        report_faults(faults, "unlisted pip lock name or missing pip coverage")
    # The report supplies len(findings) findings to annotate.
    for path, rule, severity in sorted(findings):
        error(f"{path}: {rule} ({severity})")
    if faults or findings:
        return 1
    print(
        f"Trivy scope: {len(tracked)} tracked paths, {len(targets)} coverage targets, "
        f"{len(tracked - targets)} exempt paths"
    )
    return 0


def main(root: Path | None = None, *, scanners: str = "vuln,secret", git_env: dict[str, str] | None = None) -> int:
    """Reject inherited overrides before using the configured cache and scanner."""
    overrides = trivy_overrides(os.environ)
    if overrides:
        # There are len(overrides) offending environment names.
        for name in overrides:
            error(f"remove inherited Trivy option {name}")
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

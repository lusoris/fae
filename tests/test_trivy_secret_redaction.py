# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Check the claim used to dismiss CodeQL alert 4 that secret text stays out of findings and diagnostics.

The scan cases run main() through the real scan_checkout() and report parser without the Trivy binary.
The live cases in tests/test_trivy_scope.py already compare annotation lines for planted secrets and skip
without Trivy unless FAE_REQUIRE_TRIVY=1. These cases cover malformed-report errors, scope faults, and
annotations without the binary.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tool_loader

scan = tool_loader.load_tool("tools/trivy_scan/scan.py")
SENTINEL = "fae-redaction-sentinel-7f3a"
TRACKED = ("a.env", "b.env", "requirements.txt")
# The binary exemption must stay tracked and uncovered, or scan_checkout() stops at the coverage fault.
INDEX = (*TRACKED, *scan.BINARY_PATHS)


def secret_entry(**changes: object) -> dict:
    """Build a Trivy finding with synthetic secret text and allow fields to be replaced or removed."""
    entry = {
        "RuleID": "aws-access-key-id",
        "Category": "AWS",
        "Severity": "HIGH",
        "Title": SENTINEL,
        "StartLine": 1,
        "EndLine": 1,
        "Code": {"Lines": [{"Number": 1, "Content": SENTINEL, "IsCause": True}]},
        "Match": SENTINEL,
    }
    # bound: len(changes) field overrides.
    for key, value in changes.items():
        if value is None:
            entry.pop(key, None)
        else:
            entry[key] = value
    return entry


def trivy_run(returncode: int, rows: list[dict], **header: object) -> subprocess.CompletedProcess[bytes]:
    """Build a completed Trivy process with a v2 filesystem report."""
    report = {"SchemaVersion": 2, "ArtifactType": "filesystem", "ArtifactName": ".", "Results": rows}
    report.update(header)
    return subprocess.CompletedProcess(["trivy"], returncode, json.dumps(report).encode("utf-8"), b"")


def canary_rows() -> list[dict]:
    """Build one coverage canary row per tracked text path and skip the binary exemption."""
    # bound: len(TRACKED) paths.
    return [
        {"Target": path, "Secrets": [secret_entry(RuleID=scan.COVERAGE_RULE, Severity="CRITICAL")]}
        for path in TRACKED
    ]


def run_main(
    coverage_rows: list[dict], final_rows: list[dict], final_returncode: int,
    *, coverage_header: dict[str, object] | None = None, final_header: dict[str, object] | None = None,
) -> tuple[int, str]:
    """Run the scan against synthetic reports and return its status and the raw stdout text."""
    stdout = io.StringIO()
    runs = (
        trivy_run(0, coverage_rows, **(coverage_header or {})),
        trivy_run(final_returncode, final_rows, **(final_header or {})),
    )
    with tempfile.TemporaryDirectory() as directory:
        with (
            mock.patch.object(scan, "tracked_paths", return_value=set(INDEX)),
            mock.patch.object(scan, "tracked_sizes", return_value=dict.fromkeys(INDEX, 64)),
            mock.patch.object(scan, "run_trivy", side_effect=runs),
            mock.patch.object(scan, "trivy_environment_ok", return_value=True),
            mock.patch.dict(os.environ, {"FAE_TRIVY_CACHE": directory}),
            contextlib.redirect_stdout(stdout),
        ):
            status = scan.main(Path(directory))
    return status, stdout.getvalue()


MALFORMED = (
    (
        "missing RuleID",
        [{"Target": "a.env", "Secrets": [secret_entry(RuleID=None)]}],
        ["::error::Trivy report contains a Secrets finding without an ID"],
    ),
    (
        "empty RuleID",
        [{"Target": "a.env", "Secrets": [secret_entry(RuleID="")]}],
        ["::error::Trivy report contains a Secrets finding without an ID"],
    ),
    (
        "non-string RuleID",
        [{"Target": "a.env", "Secrets": [secret_entry(RuleID={"value": SENTINEL})]}],
        ["::error::Trivy report contains a Secrets finding without an ID"],
    ),
    (
        "invalid Severity",
        [{"Target": "a.env", "Secrets": [secret_entry(Severity=SENTINEL)]}],
        ["::error::Trivy report contains a Secrets finding without a valid severity"],
    ),
    (
        "missing Severity",
        [{"Target": "a.env", "Secrets": [secret_entry(Severity=None)]}],
        ["::error::Trivy report contains a Secrets finding without a valid severity"],
    ),
    (
        "object Severity",
        [{"Target": "a.env", "Secrets": [secret_entry(Severity={"value": SENTINEL})]}],
        ["::error::Trivy report contains a Secrets finding without a valid severity"],
    ),
    (
        "non-object entry",
        [{"Target": "a.env", "Secrets": [SENTINEL]}],
        ["::error::Trivy report contains a Secrets finding without an ID"],
    ),
    (
        "non-list Secrets field",
        [{"Target": "a.env", "Secrets": SENTINEL}],
        ["::error::Trivy report has an invalid Secrets field"],
    ),
    (
        "empty findings Target",
        [{"Target": "", "Secrets": [secret_entry()]}],
        ["::error::Trivy findings report contains a target without a path"],
    ),
)


class TrivySecretRedactionTest(unittest.TestCase):
    """Check finding metadata, malformed-report errors, scope faults, and annotations for secret text."""

    def test_findings_keep_only_path_rule_severity_and_type(self) -> None:
        """Check that the parser returns four metadata fields and prints nothing."""
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            findings = scan.report_findings([{"Target": "a.env", "Secrets": [secret_entry()]}])

        self.assertEqual(findings, [("a.env", "aws-access-key-id", "HIGH", "Secrets")])
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn(SENTINEL, repr(findings))

    def test_malformed_reports_never_echo_secret_text(self) -> None:
        """Check that each malformed report produces exactly one redacted error and exits with status 1."""
        coverage_rows = canary_rows()
        valid_final = [{"Target": "a.env", "Secrets": [secret_entry()]}]
        # bound: len(MALFORMED) malformed final reports.
        cases = [
            (case, coverage_rows, final_rows, expected, {})
            for case, final_rows, expected in MALFORMED
        ]
        cases.extend((
            (
                "empty coverage Target",
                [{"Target": "", "Secrets": [secret_entry()]}],
                valid_final,
                ["::error::Trivy coverage report contains a target without a path"],
                {},
            ),
            (
                "final SchemaVersion 1",
                coverage_rows,
                valid_final,
                ["::error::Trivy findings scan did not return a v2 report for the checkout"],
                {"final_header": {"SchemaVersion": 1}},
            ),
            (
                "final Results not a list",
                coverage_rows,
                valid_final,
                ["::error::Trivy findings report has an invalid Results field"],
                {"final_header": {"Results": SENTINEL}},
            ),
            (
                "coverage SchemaVersion 1",
                coverage_rows,
                valid_final,
                ["::error::Trivy coverage scan did not return a v2 report for the checkout"],
                {"coverage_header": {"SchemaVersion": 1}},
            ),
        ))

        # bound: len(MALFORMED) + 4 scan cases.
        for case, coverage, final, expected, headers in cases:
            with self.subTest(case=case):
                status, output = run_main(coverage, final, 1, **headers)
                self.assertEqual(status, 1)
                self.assertEqual(output, "\n".join((*expected, "")))
                self.assertNotIn(SENTINEL, output)

    def test_final_scan_prints_paths_rules_and_severities_only(self) -> None:
        """Check status 1 and four exact output lines in order.

        Expect the coverage annotation, the pip fault line, the fault summary with its display
        limit, and the final annotation for the remaining path.
        """
        coverage_rows = canary_rows() + [{"Target": "b.env", "Secrets": [secret_entry()]}]
        final_rows = [
            {"Target": "a.env", "Secrets": [secret_entry()]},
            {"Target": "b.env", "Secrets": [secret_entry()]},
        ]

        status, output = run_main(coverage_rows, final_rows, 1)

        self.assertEqual(status, 1)
        expected = (
            "::error::b.env: aws-access-key-id (HIGH)",
            "::error::requirements.txt: unlisted pip lock name or missing pip coverage",
            "Trivy scope faults: 1 (showing at most 50)",
            "::error::a.env: aws-access-key-id (HIGH)",
        )
        self.assertEqual(output, "\n".join((*expected, "")))
        self.assertNotIn(SENTINEL, output)

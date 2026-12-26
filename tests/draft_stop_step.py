# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""DRAFT_STOP_STEP_LINES: the lines of the workflow step that fails a draft pull request.

Defines that one tuple and nothing else; importing this module has no side effect.
"""

DRAFT_STOP_STEP_LINES = (
    "      - name: Stop on a draft pull request",
    "        if: github.event.pull_request.draft == true",
    "        shell: bash",
    "        env:",
    "          TITLE: Gate not run on a draft",
    "          MESSAGE: >-",
    "            The gate did not run because the pull request is a draft.",
    "            It runs when the pull request is marked ready for review.",
    "        run: |",
    "          echo \"::error title=$TITLE::$MESSAGE\"",
    "          echo \"$MESSAGE\" >> \"$GITHUB_STEP_SUMMARY\"",
    "          exit 1",
)

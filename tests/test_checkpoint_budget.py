# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for how checkpoint.py's ``_run`` ends when its shared budget runs out.

The command runner is a stub that expires the budget while the command runs,
so no process starts and no test waits for a clock.

Classes: positive (a result and a failure inside the budget pass through),
negative (a late success and a late failure end the judgement), boundary (an
interrupt or an exit at a spent budget is never replaced).
"""

from __future__ import annotations

import sys
import unittest
from collections.abc import Callable
from unittest import mock

from tool_loader import load_tool

SCRIPTS = ".config/lefthook/scripts"


class RunBudgetTest(unittest.TestCase):
    """``_run`` with a stubbed command and a budget that may end during it."""

    def setUp(self) -> None:
        """Load the hook modules without leaving ``common`` in ``sys.modules``."""
        modules = mock.patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        self.common = load_tool(f"{SCRIPTS}/common.py")
        self.checkpoint = load_tool(f"{SCRIPTS}/checkpoint.py")

    def _run(self, outcome: Callable[[], str], *, spent: bool) -> str:
        """Run one stubbed command; ``spent`` ends the budget before it returns."""
        budget = self.common.HookBudget(60)

        def command(*_args: object, capture_result: bool = False, **_kwargs: object) -> str:
            """Stand in for the child process; ``_run`` requires the ``capture_result`` name."""
            if spent:
                budget.expires = float("-inf")
            return outcome()

        with mock.patch.object(self.checkpoint, "run_bounded", command):
            return self.checkpoint._run(["git", "status"], ".", budget=budget)

    def _raising(self, error: BaseException) -> Callable[[], str]:
        """Return an outcome that raises ``error``."""
        return mock.Mock(side_effect=error)

    def test_result_inside_the_budget_is_returned(self) -> None:
        """A command that ends in time hands back its output."""
        self.assertEqual(self._run(lambda: "out", spent=False), "out")

    def test_failure_inside_the_budget_is_a_checkpoint_error(self) -> None:
        """A command that fails in time is reported as its own failure."""
        with self.assertRaisesRegex(self.checkpoint.CheckpointError, "broken"):
            self._run(self._raising(self.common.HookError("broken")), spent=False)

    def test_late_success_ends_the_judgement(self) -> None:
        """A result that arrives after the deadline still counts as spent."""
        with self.assertRaises(self.checkpoint._BudgetExhausted):
            self._run(lambda: "out", spent=True)

    def test_late_failure_ends_the_judgement(self) -> None:
        """A failure after the deadline is the budget's end and keeps its cause."""
        with self.assertRaises(self.checkpoint._BudgetExhausted) as caught:
            self._run(self._raising(self.common.HookError("broken")), spent=True)
        self.assertIsInstance(caught.exception.__cause__, self.common.HookError)

    def test_interrupt_and_exit_pass_through_a_spent_budget(self) -> None:
        """An interrupt or an exit at the deadline is not turned into a budget error."""
        for error in (KeyboardInterrupt, SystemExit):
            with self.subTest(error=error.__name__), self.assertRaises(error):
                self._run(self._raising(error()), spent=True)


if __name__ == "__main__":
    unittest.main()

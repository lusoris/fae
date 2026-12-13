# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Shared environment setup helpers for scanner scope unit test suites."""

from __future__ import annotations

import os
import unittest
from unittest import mock

MAX_SETTINGS = 32


def clear_import_settings(case: unittest.TestCase, settings: tuple[str, ...]) -> None:
    """Patch os.environ for case, remove each variable in settings, and register cleanup.

    Raises ValueError when settings holds more than MAX_SETTINGS variable names.
    """
    if len(settings) > MAX_SETTINGS:
        raise ValueError(f"settings count {len(settings)} exceeds {MAX_SETTINGS}")
    environment = mock.patch.dict(os.environ)
    environment.start()
    case.addCleanup(environment.stop)
    for name in settings:  # bound: MAX_SETTINGS variable names
        os.environ.pop(name, None)

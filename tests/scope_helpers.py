# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Shared environment helpers for unit test modules: clear_import_settings and scan_root.

Defines those two functions and their constants and nothing else; importing this module reads no file and no
environment variable and raises no SkipTest, on a platform with or without os.O_NOFOLLOW and os.O_NONBLOCK.
"""

from __future__ import annotations

import os
import pathlib
import stat
import unittest
from collections.abc import Mapping
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_SETTINGS = 32
SCAN_ROOT_ENV = "BULLSHIFT_SECRET_SCAN_ROOT"
ROOT_VALUE_RULE = "must name an absolute directory that is not a symbolic link"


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


def scan_root(environ: Mapping[str, str], variable: str = SCAN_ROOT_ENV) -> pathlib.Path:
    """Return the directory that holds the files read as data: the variable's value, else the repository root.

    variable is BULLSHIFT_SECRET_SCAN_ROOT unless the caller names another; the fault text names it. A set value must be a
    non-empty absolute path whose own entry is a directory and not a symbolic link (a trailing slash is dropped
    first, so it cannot make a link look like a directory); anything else raises ValueError."""
    value = environ.get(variable)
    if value is None:
        return ROOT
    path = pathlib.Path(value)
    try:
        mode = os.lstat(path).st_mode if value and path.is_absolute() else 0
    except (OSError, ValueError) as error:
        raise ValueError(f"{variable} {ROOT_VALUE_RULE}") from error
    if not stat.S_ISDIR(mode):
        raise ValueError(f"{variable} {ROOT_VALUE_RULE}")
    return path

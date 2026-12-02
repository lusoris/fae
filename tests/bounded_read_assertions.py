# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Shared assertions for bounded-read fixture tests."""

import errno
import pathlib
import unittest
from unittest import mock


def assert_regular_file_refusal(
    test: unittest.TestCase, error: OSError, path: pathlib.Path, communicate: mock.Mock,
) -> None:
    """Check the regular-file diagnostic and that the refusing child exited."""
    test.assertEqual(error.errno, errno.EINVAL)
    test.assertEqual(error.filename, path)
    test.assertEqual(error.strerror, "expected a regular file")
    communicate.assert_called_once()
    test.assertEqual(communicate.call_args.args[0].returncode, 2)

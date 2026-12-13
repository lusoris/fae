# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Shared fixtures and assertion helpers for the research import test suites.

Provides ``EXTRA_LOAD_ERROR_CASES`` and the per-case ``extra_load_error_files``
context manager for malformed and missing ``--extra`` rule files shared by
``test_check_tree.py`` and ``test_content_scan.py``, plus
``assert_masked_argument_error`` for the masked unrecognized-argument check both
CLI suites run.
"""

from __future__ import annotations

import io
import pathlib
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager, redirect_stderr
from unittest import mock

EXTRA_LOAD_ERROR_CASES: tuple[tuple[str, bytes | None], ...] = (
    ("bad line", b"person\tZebedee\nno tab\n"),
    ("bad regex", b"person\tZebedee\nperson\t(x\n"),
    ("too big", b"person\tZebedee\n" * 4),
    ("not utf-8", b"person\tZebedee\xff\n"),
    ("missing", None),
)


@contextmanager
def extra_load_error_files(
    scan_module: object,
    raw: bytes | None,
) -> Iterator[tuple[pathlib.Path, pathlib.Path]]:
    """Create a temporary ``--extra`` rule fixture, patch ``MAX_EXTRA_BYTES``, and yield ``(root, rules)``.

    Creates a temporary directory ``root`` on disk with a ``Zebedee/`` subdirectory, writes ``raw``
    to ``Zebedee/rules.tsv`` on disk when ``raw`` is not ``None`` (leaving ``Zebedee/rules.tsv``
    absent when ``raw`` is ``None``), patches ``scan_module.MAX_EXTRA_BYTES`` to ``40`` (with
    ``create=True``), and yields ``(root, rules)``. Restores ``scan_module.MAX_EXTRA_BYTES`` and
    removes the temporary directory ``root`` and its contents from disk on exit.
    """
    with (
        tempfile.TemporaryDirectory() as tmp,
        mock.patch.object(scan_module, "MAX_EXTRA_BYTES", 40, create=True),
    ):
        root = pathlib.Path(tmp)
        rules = root / "Zebedee" / "rules.tsv"
        rules.parent.mkdir()
        if raw is not None:
            rules.write_bytes(raw)
        yield root, rules


def assert_masked_argument_error(
    test_case: unittest.TestCase,
    main_fn: Callable[[list[str]], int],
    base_args: list[str],
) -> None:
    """Run ``main_fn`` with ``base_args`` plus a stray mail address and assert masked usage exit 2.

    Calls ``main_fn([*base_args, address])`` with a runtime-assembled mail address while
    redirecting stderr, asserts ``SystemExit`` is raised with code ``2``, and checks that
    ``usage:`` and ``unrecognized arguments`` appear in stderr while ``mple`` does not.
    Returns ``None`` and makes no disk changes of its own.
    """
    address = "bob" + chr(64) + "exa" + "mple.org"
    err = io.StringIO()
    with redirect_stderr(err), test_case.assertRaises(SystemExit) as caught:
        main_fn([*base_args, address])
    stderr = err.getvalue()
    test_case.assertEqual(caught.exception.code, 2)
    test_case.assertIn("usage:", stderr)
    test_case.assertIn("unrecognized arguments", stderr)
    test_case.assertNotIn("mple", stderr)

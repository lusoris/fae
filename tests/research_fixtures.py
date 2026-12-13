# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Shared fixtures and assertion helpers for the research import test suites.

Provides the malformed and missing ``--extra`` rule cases shared by
``test_check_tree.py`` and ``test_content_scan.py``, plus the masked
unrecognized-argument error check both CLI suites run.
"""

from __future__ import annotations

import io
import pathlib
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import redirect_stderr
from unittest import mock

EXTRA_LOAD_ERROR_CASES: tuple[tuple[str, bytes | None], ...] = (
    ("bad line", b"person\tZebedee\nno tab\n"),
    ("bad regex", b"person\tZebedee\nperson\t(x\n"),
    ("too big", b"person\tZebedee\n" * 4),
    ("not utf-8", b"person\tZebedee\xff\n"),
    ("missing", None),
)


def extra_load_error_cases(
    test_case: unittest.TestCase,
    scan_module: object,
) -> Iterator[tuple[pathlib.Path, pathlib.Path]]:
    """Yield ``(root, rules)`` for each malformed or missing ``--extra`` rule case.

    For each ``(case, raw)`` pair in ``EXTRA_LOAD_ERROR_CASES``, enters
    ``test_case.subTest(case=case)``, creates a temporary directory ``root`` with a ``Zebedee/``
    subdirectory (writing ``raw`` to ``Zebedee/rules.tsv`` on disk when ``raw`` is not ``None``),
    patches ``scan_module.MAX_EXTRA_BYTES`` to ``40``, and yields ``(root, rules)``. Removes the
    temporary directory from disk after each case finishes.
    """
    for case, raw in EXTRA_LOAD_ERROR_CASES:  # bound: 5 malformed or missing --extra cases
        with (
            test_case.subTest(case=case),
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

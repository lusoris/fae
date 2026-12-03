# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Planted for one CI run to show the Semgrep job failing; the next commit removes it."""

import pickle
import sys

pickle.loads(sys.stdin.buffer.read())

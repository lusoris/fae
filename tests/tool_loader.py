# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Load a tool script under tools/ as a module for its unit tests.

``unittest discover -s tests`` puts this folder on the module path, so a
test imports this helper by name and loads its tool by repository-relative
path. The tool's own folder is never added to the module path.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from types import ModuleType

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_tool(rel: str) -> ModuleType:
    """Import the tool at ``rel`` (relative to the repository root) and return it."""
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load tool: {rel}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that renovate.json extends the fleet Renovate preset github>plurano/horistes.

The fleet preset carries the shared Renovate defaults of every repository of the
family. A configuration that names only config:recommended drops them, so the check
below refuses it. The accepted reference form is an allow-list: github> or local>,
the repository plurano/horistes, an optional :default preset name and an optional #ref.
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIG = ROOT / "renovate.json"
REFERENCE = re.compile(r"^(?:github|local)>plurano/horistes(?::default)?(?:#[\w.\-/]+)?$")
MAX_EXTENDS = 64  # upper bound on preset references read from one configuration


def extends_fleet_preset(config: dict) -> bool:
    """Return True when the extends list of a Renovate configuration names the fleet preset."""
    extends = config.get("extends", [])
    if not isinstance(extends, list):
        raise ValueError(f"renovate extends must be a list, got {type(extends).__name__}")
    if len(extends) > MAX_EXTENDS:
        raise ValueError(f"renovate extends holds {len(extends)} entries, more than {MAX_EXTENDS}")
    return any(isinstance(ref, str) and REFERENCE.fullmatch(ref) is not None for ref in extends)


class Positive(unittest.TestCase):
    def test_repository_config_extends_the_fleet_preset(self) -> None:
        """renovate.json of this repository names github>plurano/horistes."""
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        self.assertTrue(extends_fleet_preset(config), f"{CONFIG.name} does not extend github>plurano/horistes")


class Negative(unittest.TestCase):
    def test_recommended_alone_is_refused(self) -> None:
        """config:recommended without the fleet preset is refused."""
        self.assertFalse(extends_fleet_preset({"extends": ["config:recommended"]}))

    def test_lookalike_presets_are_refused(self) -> None:
        """A fork, a nested path or another preset of the same repository is not the fleet preset."""
        lookalikes = ["github>plurano/horistes-fork", "github>evil/plurano/horistes",
                      "github>plurano/horistes:settings-sync"]
        self.assertFalse(extends_fleet_preset({"extends": lookalikes}))

    def test_extends_that_is_not_a_list_is_an_error(self) -> None:
        """A string in place of the extends list is an error, not a pass."""
        with self.assertRaises(ValueError):
            extends_fleet_preset({"extends": "github>plurano/horistes"})

    def test_reference_with_trailing_newline_is_refused(self) -> None:
        """A reference with a trailing newline is outside the allow-list, with or without a #ref pin."""
        for ref in ("github>plurano/horistes\n", "github>plurano/horistes#v1\n"):
            with self.subTest(ref=ref):
                self.assertFalse(extends_fleet_preset({"extends": [ref]}))


class Boundary(unittest.TestCase):
    def test_pinned_named_and_local_forms_are_accepted(self) -> None:
        """A #ref pin, the :default name and the local> form all name the fleet preset."""
        for ref in ("github>plurano/horistes#v1", "github>plurano/horistes:default", "local>plurano/horistes"):
            with self.subTest(ref=ref):
                self.assertTrue(extends_fleet_preset({"extends": [ref]}))

    def test_missing_extends_is_refused(self) -> None:
        """A configuration without extends does not extend the fleet preset."""
        self.assertFalse(extends_fleet_preset({}))

    def test_extends_at_the_bound_is_read_and_above_it_is_an_error(self) -> None:
        """64 entries with the preset last pass; 65 entries raise."""
        at_bound = ["config:recommended"] * (MAX_EXTENDS - 1) + ["github>plurano/horistes"]
        self.assertTrue(extends_fleet_preset({"extends": at_bound}))
        with self.assertRaises(ValueError):
            extends_fleet_preset({"extends": at_bound + ["config:recommended"]})


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Compare the Renovate ref validators with git check-ref-format under refs/tags/.

The 766-entry corpus covers all strings of length one through three over the
eight-character alphabet ``aA1_+.-/``, the 13 PARTS entries, and all 169 ordered
PARTS pairs separated by a slash. The boundary test puts each PARTS entry
first, inside, and last. Both validators deliberately refuse the
sampled characters outside the production allow-list even where Git accepts
them. Each Git call has a ten-second timeout. Exit 0 accepts the ref, exit 1
refuses it, and any other exit fails the test.
"""

from __future__ import annotations

import itertools
import os
import shutil
import subprocess
import unittest

try:
    from test_renovate_preset import is_fleet_reference, is_ref_name
except ModuleNotFoundError:  # pragma: no cover
    from tests.test_renovate_preset import is_fleet_reference, is_ref_name  # type: ignore[no-redef]

GIT = shutil.which("git")
GIT_DEADLINE_S = 10.0
ALPHABET = "aA1_+.-/"
MAX_LENGTH = 3
PARTS = ("a", ".a", "a.", "a.lock", "a..b", "-a", "+a", "a+b", "", "lock", ".lock", "a.lockb", "Zz09")
OUTSIDE = " ~^:?*[\\@!#{}é\x7f\t"
FLEET = "github>plurano/horistes#"


def corpus() -> list[str]:
    """Return ALPHABET strings of lengths 1 through MAX_LENGTH, PARTS, and slash-joined ordered PARTS pairs."""
    refs = []
    # bound: MAX_LENGTH lengths.
    for length in range(1, MAX_LENGTH + 1):
        # bound: len(ALPHABET) ** length strings.
        for chars in itertools.product(ALPHABET, repeat=length):
            refs.append("".join(chars))
    refs.extend(PARTS)
    # bound: len(PARTS) ** 2 ordered pairs.
    for left, right in itertools.product(PARTS, repeat=2):
        refs.append(f"{left}/{right}")
    return refs


def git_accepts(ref: str) -> bool:
    """Check refs/tags/<ref> within GIT_DEADLINE_S, mapping exits 0 and 1 to True and False and raising otherwise."""
    assert GIT is not None, "git is not installed"
    env = os.environ.copy()
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    result = subprocess.run(
        [GIT, "check-ref-format", "refs/tags/" + ref],
        capture_output=True,
        timeout=GIT_DEADLINE_S,
        check=False,
        env=env,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise AssertionError(f"git check-ref-format for {ref!r} exited {result.returncode}: {result.stderr!r}")


@unittest.skipIf(GIT is None, "git is not installed")
class RefNameOracleTest(unittest.TestCase):
    def test_alphabet_refs_agree_with_git(self) -> None:
        """Check that both validators agree with Git on all 766 corpus entries and that Git gives both verdicts."""
        refs = corpus()
        self.assertEqual(len(refs), 766)
        disagreements = []
        git_verdicts = set()
        # bound: 766 corpus entries, checked above.
        for ref in refs:
            git_verdict = git_accepts(ref)
            ref_verdict = is_ref_name(ref)
            fleet_verdict = is_fleet_reference(FLEET + ref)
            git_verdicts.add(git_verdict)
            if git_verdict != ref_verdict or git_verdict != fleet_verdict:
                disagreements.append((ref, git_verdict, ref_verdict, fleet_verdict))
        self.assertEqual(disagreements, [])
        self.assertEqual(git_verdicts, {True, False})

    def test_refs_outside_the_alphabet_are_refused(self) -> None:
        """Check that both validators refuse each sampled character outside the production allow-list."""
        # bound: len(OUTSIDE) characters.
        for char in OUTSIDE:
            with self.subTest(char=char):
                ref = f"a{char}b"
                self.assertFalse(is_ref_name(ref))
                self.assertFalse(is_fleet_reference(FLEET + ref))

    def test_each_component_rule_applies_in_every_position(self) -> None:
        """Catch position-specific rules by comparing both validators with Git for all 13 PARTS entries.

        Put each entry first, inside, and last.
        """
        # bound: len(PARTS) entries.
        for part in PARTS:
            # bound: three positions per entry.
            for ref in (f"{part}/b", f"a/{part}/b", f"a/{part}"):
                with self.subTest(ref=ref):
                    git_verdict = git_accepts(ref)
                    self.assertEqual(is_ref_name(ref), git_verdict)
                    self.assertEqual(is_fleet_reference(FLEET + ref), git_verdict)

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Fail while a dated exception in this repository is inside its expiry warning window.

Each exception registry here fails once an entry expires, and that failure reaches every
branch on the same day. This test fails earlier, while the entry still holds, so a fix or a
recorded renewal lands before the expiry date.

The window follows the Praetor audit warning (internal/config/exceptions.go, WarningDays):
min(14, interval // 2) days. The interval is the category's length (B 3, C 10, D 120 days)
or, for category A, the days from entered to expires. An entry with no category, or a
category A entry without both dates, gets 14 days.

Registries read:

- tests/test_regex_anchor_lint.py, TRACKED_SCAN_EXCEPTIONS
- .config/semgrep/exceptions.json and .config/semgrep/inline-exceptions.json
- .gitleaks.toml, [[allowlists]] descriptions
- .standards.yaml, exceptions
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import re
import tomllib
import unittest

import tool_loader

try:
    import test_regex_anchor_lint
except ModuleNotFoundError:  # pragma: no cover
    from tests import test_regex_anchor_lint  # type: ignore[no-redef]

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

ROOT = tool_loader.ROOT
# Not taken from tests/test_secret_scope.py: that module skips itself at import on a platform without
# os.O_NOFOLLOW, which would skip this whole module with it. ReaderTests holds both copies equal.
INTERVALS = tool_loader.load_tool("tools/semgrep_scan/scan.py").INTERVALS
# The trailing fields of a .gitleaks.toml allow-list description; tests/test_secret_scope.py checks the full format.
DESCRIPTION_FIELDS = re.compile(
    r" \| category: (?P<category>[ABCD]) \| entered: (?P<entered>\d{4}-\d{2}-\d{2})"
    r" \| expires: (?P<expires>\d{4}-\d{2}-\d{2})\Z"
)
MAX_WARNING_DAYS = 14
MAX_ENTRIES = 256
ANCHOR_SOURCE = "tests/test_regex_anchor_lint.py"
SEMGREP_SOURCES = (".config/semgrep/exceptions.json", ".config/semgrep/inline-exceptions.json")
GITLEAKS_SOURCE = ".gitleaks.toml"
STANDARDS_SOURCE = ".standards.yaml"
MISSING_YAML = (
    "PyYAML is required to read .standards.yaml; install it with "
    "`python3 -m pip install --require-hashes -r requirements-test.txt`"
)
TODAY = datetime.date(2026, 12, 9)


@dataclasses.dataclass(frozen=True)
class DatedException:
    """One exception entry reduced to what the warning window needs."""

    source: str
    target: str
    category: str | None
    entered: datetime.date | None
    expires: datetime.date


def warning_days(entry: DatedException) -> int:
    """Return the days before expiry at which the entry falls due, as Praetor's WarningDays does."""
    if entry.category in INTERVALS:
        return min(MAX_WARNING_DAYS, INTERVALS[entry.category] // 2)
    if entry.category == "A" and entry.entered is not None:
        interval = max(0, (entry.expires - entry.entered).days)
        return min(MAX_WARNING_DAYS, interval // 2)
    return MAX_WARNING_DAYS


def due_faults(entries: list[DatedException], today: datetime.date) -> list[str]:
    """Return one fault per entry that has expired or is inside its warning window on today."""
    faults = []
    for entry in entries[:MAX_ENTRIES]:  # HISS-02: bounded by MAX_ENTRIES.
        days_left = (entry.expires - today).days
        window = warning_days(entry)
        where = f"{entry.source}: {entry.target}"
        if days_left < 0:
            faults.append(f"{where} expired on {entry.expires}")
        elif days_left <= window:
            faults.append(
                f"{where} expires on {entry.expires}, {days_left} of its {window} warning days left on {today}: "
                "land the fix or renew the entry through a recorded decision"
            )
    if len(entries) > MAX_ENTRIES:
        faults.append(f"{len(entries)} exception entries exceed the bound of {MAX_ENTRIES}")
    return faults


def parse_day(value: object, where: str) -> datetime.date:
    """Parse a YYYY-MM-DD string or pass a date through; anything else fails the test."""
    if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
        return value
    if not isinstance(value, str):
        raise AssertionError(f"{where}: expected a YYYY-MM-DD date, got {value!r}")
    try:
        day = datetime.date.fromisoformat(value)
    except ValueError as error:
        raise AssertionError(f"{where}: expected a YYYY-MM-DD date, got {value!r}") from error
    if day.isoformat() != value:
        raise AssertionError(f"{where}: expected a YYYY-MM-DD date, got {value!r}")
    return day


def entry_list(value: object, where: str) -> list:
    """Return value as a bounded list, failing on any other shape."""
    if not isinstance(value, list) or len(value) > MAX_ENTRIES:
        raise AssertionError(f"{where}: expected a list of at most {MAX_ENTRIES} entries")
    return value


def entry_map(value: object, where: str) -> dict:
    """Return value as a mapping, failing on any other shape."""
    if not isinstance(value, dict):
        raise AssertionError(f"{where}: expected a mapping, got {type(value).__name__}")
    return value


def anchor_lint_dates(exceptions: tuple) -> list[DatedException]:
    """Read the regex anchor lint's ScanException entries."""
    if len(exceptions) > MAX_ENTRIES:
        raise AssertionError(f"{ANCHOR_SOURCE}: more than {MAX_ENTRIES} exception entries")
    return [
        DatedException(ANCHOR_SOURCE, entry.path, entry.category, entry.entered, entry.expires)
        for entry in exceptions  # HISS-02: bounded by MAX_ENTRIES above.
    ]


def semgrep_dates(source: str, text: str) -> list[DatedException]:
    """Read one Semgrep exception file: a JSON list of entries with path, category, entered and expires."""
    dates = []
    for index, raw in enumerate(entry_list(json.loads(text), source)):  # Bounded by entry_list.
        where = f"{source}[{index}]"
        entry = entry_map(raw, where)
        dates.append(DatedException(
            source,
            str(entry.get("path")),
            entry.get("category"),
            parse_day(entry.get("entered"), f"{where}.entered"),
            parse_day(entry.get("expires"), f"{where}.expires"),
        ))
    return dates


def gitleaks_dates(text: str) -> list[DatedException]:
    """Read the category and dates that each .gitleaks.toml allow-list description carries."""
    config = entry_map(tomllib.loads(text), GITLEAKS_SOURCE)
    dates = []
    for index, raw in enumerate(entry_list(config.get("allowlists", []), GITLEAKS_SOURCE)):  # Bounded.
        where = f"{GITLEAKS_SOURCE} allowlists[{index}]"
        item = entry_map(raw, where)
        description = item.get("description")
        match = DESCRIPTION_FIELDS.search(description) if isinstance(description, str) else None
        if match is None:
            raise AssertionError(f"{where}: description carries no category, entered and expires fields")
        dates.append(DatedException(
            GITLEAKS_SOURCE,
            f"allowlists[{index}] {item.get('paths')}",
            match["category"],
            parse_day(match["entered"], f"{where}.entered"),
            parse_day(match["expires"], f"{where}.expires"),
        ))
    return dates


def standards_dates(text: str) -> list[DatedException]:
    """Read .standards.yaml exceptions; category and entered are optional there."""
    if yaml is None:
        raise AssertionError(MISSING_YAML)
    manifest = entry_map(yaml.safe_load(text), STANDARDS_SOURCE)
    dates = []
    for index, raw in enumerate(entry_list(manifest.get("exceptions", []), STANDARDS_SOURCE)):  # Bounded.
        where = f"{STANDARDS_SOURCE} exceptions[{index}]"
        entry = entry_map(raw, where)
        entered = entry.get("entered")
        dates.append(DatedException(
            STANDARDS_SOURCE,
            f"{entry.get('rule')} {entry.get('path')}",
            entry.get("category"),
            None if entered is None else parse_day(entered, f"{where}.entered"),
            parse_day(entry.get("expires"), f"{where}.expires"),
        ))
    return dates


def repository_dates() -> dict[str, list[DatedException]]:
    """Read every exception registry of the repository, keyed by source path."""
    found = {ANCHOR_SOURCE: anchor_lint_dates(test_regex_anchor_lint.TRACKED_SCAN_EXCEPTIONS)}
    for source in SEMGREP_SOURCES:  # Two sources.
        found[source] = semgrep_dates(source, (ROOT / source).read_text(encoding="utf-8"))
    found[GITLEAKS_SOURCE] = gitleaks_dates((ROOT / GITLEAKS_SOURCE).read_text(encoding="utf-8"))
    found[STANDARDS_SOURCE] = standards_dates((ROOT / STANDARDS_SOURCE).read_text(encoding="utf-8"))
    return found


def dated(category: str | None, expires_in: int, entered_ago: int | None = 0) -> DatedException:
    """Build a planted entry relative to TODAY."""
    entered = None if entered_ago is None else TODAY - datetime.timedelta(days=entered_ago)
    return DatedException("planted", "file.py", category, entered, TODAY + datetime.timedelta(days=expires_in))


class WindowTests(unittest.TestCase):
    """The warning window follows Praetor's WarningDays for every category."""

    def test_category_windows(self) -> None:
        """B, C and D use half their interval up to 14 days; A uses half of entered to expires."""
        cases = {
            "B": dated("B", 3), "C": dated("C", 10), "D": dated("D", 120),
            "none": dated(None, 30), "A 10 days": dated("A", 10), "A 40 days": dated("A", 40),
            "A without entered": dated("A", 10, entered_ago=None), "A expires before entered": dated("A", -1),
            "unknown category": dated("E", 30),
        }
        expected = {
            "B": 1, "C": 5, "D": 14, "none": 14, "A 10 days": 5, "A 40 days": 14,
            "A without entered": 14, "A expires before entered": 0, "unknown category": 14,
        }
        self.assertEqual({name: warning_days(entry) for name, entry in cases.items()}, expected)

    def test_window_edges(self) -> None:
        """A category C entry falls due 5 days before expiry, stays due on its last day, and then expires."""
        self.assertEqual(due_faults([dated("C", 6, entered_ago=4)], TODAY), [])
        for days in (5, 1, 0):  # Three boundary days.
            with self.subTest(days=days):
                faults = due_faults([dated("C", days, entered_ago=10 - days)], TODAY)
                self.assertEqual(len(faults), 1)
                self.assertIn(f"{days} of its 5 warning days left on {TODAY}", faults[0])
        yesterday = TODAY - datetime.timedelta(days=1)
        self.assertEqual(due_faults([dated("C", -1)], TODAY), [f"planted: file.py expired on {yesterday}"])

    def test_entry_bound(self) -> None:
        """More entries than the bound is itself a fault, not a silent truncation."""
        entries = [dated("D", 100)] * (MAX_ENTRIES + 1)
        bound = f"{MAX_ENTRIES + 1} exception entries exceed the bound of {MAX_ENTRIES}"
        self.assertEqual(due_faults(entries, TODAY), [bound])
        with self.assertRaisesRegex(AssertionError, "more than 256 exception entries"):
            anchor_lint_dates(tuple(test_regex_anchor_lint.TRACKED_SCAN_EXCEPTIONS[:1]) * (MAX_ENTRIES + 1))


class ReaderTests(unittest.TestCase):
    """Each registry reader returns planted entries and refuses malformed ones."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail rather than skip when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_anchor_lint_entry_falls_due(self) -> None:
        """A category C anchor lint exception 3 days from expiry is due."""
        planted = test_regex_anchor_lint.ScanException(
            path="a.py", rule=test_regex_anchor_lint.SCAN_RULE, sites=(1,), reason="planted",
            category="C", entered=TODAY - datetime.timedelta(days=7), expires=TODAY + datetime.timedelta(days=3),
        )
        faults = due_faults(anchor_lint_dates((planted,)), TODAY)
        self.assertEqual(len(faults), 1)
        self.assertTrue(faults[0].startswith(f"{ANCHOR_SOURCE}: a.py expires on 2026-12-12"), faults[0])
        self.assertEqual([entry.category for entry in anchor_lint_dates((planted,))], ["C"])
        later = dataclasses.replace(planted, expires=TODAY + datetime.timedelta(days=7))
        self.assertEqual(due_faults(anchor_lint_dates((later,)), TODAY), [], "7 days out is clear for category C")

    def test_semgrep_entry_falls_due_and_malformed_entry_fails(self) -> None:
        """A category D Semgrep entry 14 days from expiry is due, 15 days is not, and a missing date fails."""
        entry = {"path": "a.py", "rules": ["r"], "reason": "x", "category": "D", "entered": "2026-08-25"}
        due = json.dumps([dict(entry, expires="2026-12-23")])
        clear = json.dumps([dict(entry, entered="2026-08-26", expires="2026-12-24")])
        self.assertEqual(len(due_faults(semgrep_dates("s.json", due), TODAY)), 1)
        self.assertEqual(due_faults(semgrep_dates("s.json", clear), TODAY), [])
        self.assertEqual([entry.category for entry in semgrep_dates("s.json", due)], ["D"])
        with self.assertRaisesRegex(AssertionError, r"s\.json\[0\]\.expires: expected a YYYY-MM-DD date"):
            semgrep_dates("s.json", json.dumps([entry]))
        with self.assertRaisesRegex(AssertionError, r"s\.json: expected a list"):
            semgrep_dates("s.json", json.dumps({"path": "a.py"}))

    def test_gitleaks_entry_falls_due_and_bare_description_fails(self) -> None:
        """A category B allow-list entry 1 day from expiry is due; a description without dates fails."""
        planted = (
            '[[allowlists]]\ndescription = "digest | category: B | entered: 2026-12-07 | expires: 2026-12-10"\n'
            "paths = ['a']\n"
        )
        faults = due_faults(gitleaks_dates(planted), TODAY)
        self.assertEqual(len(faults), 1)
        self.assertIn("1 of its 1 warning days left on 2026-12-09", faults[0])
        self.assertEqual([entry.category for entry in gitleaks_dates(planted)], ["B"])
        with self.assertRaisesRegex(AssertionError, "description carries no category"):
            gitleaks_dates('[[allowlists]]\ndescription = "digest"\n')

    def test_gitleaks_fields_and_intervals_match_the_secret_scope_test(self) -> None:
        """The copies of the description fields and the category intervals read as tests/test_secret_scope.py's do.

        Imported here, not at module level: on a platform without os.O_NOFOLLOW the import skips this test only.
        """
        try:
            import test_secret_scope
        except ModuleNotFoundError:  # pragma: no cover
            from tests import test_secret_scope  # type: ignore[no-redef]
        self.assertEqual(INTERVALS, test_secret_scope.INTERVALS)
        live = tomllib.loads((ROOT / GITLEAKS_SOURCE).read_text(encoding="utf-8")).get("allowlists", [])
        descriptions = [item["description"] for item in live[:MAX_ENTRIES]]  # Bounded by MAX_ENTRIES.
        descriptions.append("digest | category: B | entered: 2026-12-07 | expires: 2026-12-10")
        for description in descriptions:  # Bounded by MAX_ENTRIES + 1.
            with self.subTest(description=description[:40]):
                full = test_secret_scope.DESCRIPTION.fullmatch(description)
                fields = DESCRIPTION_FIELDS.search(description)
                self.assertIsNotNone(full)
                self.assertIsNotNone(fields)
                names = ("category", "entered", "expires")
                self.assertEqual([fields[name] for name in names], [full[name] for name in names])

    def test_standards_entry_without_category_uses_fourteen_days(self) -> None:
        """A .standards.yaml entry without category or entered is due 14 days out and clear 15 days out."""
        due = "exceptions:\n  - rule: HISS-11\n    path: a.yml\n    expires: '2026-12-23'\n"
        clear = due.replace("2026-12-23", "2026-12-24")
        self.assertEqual(len(due_faults(standards_dates(due), TODAY)), 1)
        self.assertEqual(due_faults(standards_dates(clear), TODAY), [])
        with self.assertRaisesRegex(AssertionError, r"exceptions\[0\]\.expires: expected a YYYY-MM-DD date"):
            standards_dates(due.replace("'2026-12-23'", "soon"))

    def test_emptied_registries_read_as_no_entries(self) -> None:
        """A registry with every exception removed reads as no entries and no faults."""
        self.assertEqual(semgrep_dates("s.json", "[]"), [])
        self.assertEqual(gitleaks_dates("[extend]\nuseDefault = true\n"), [])
        self.assertEqual(standards_dates("version: 1\nexceptions: []\n"), [])
        self.assertEqual(anchor_lint_dates(()), [])
        self.assertEqual(due_faults([], TODAY), [])


class RepositoryTests(unittest.TestCase):
    """The repository's own exception registries."""

    @classmethod
    def setUpClass(cls) -> None:
        """Fail rather than skip when PyYAML is absent."""
        if yaml is None:
            raise AssertionError(MISSING_YAML)

    def test_every_reader_reads_every_entry(self) -> None:
        """Each reader returns one entry per item of its parsed registry, so an emptied registry passes.

        A reader that skips the entries of a non-empty registry still fails, whatever the file's layout.
        """
        found = repository_dates()
        self.assertEqual(sorted(found), sorted((ANCHOR_SOURCE, *SEMGREP_SOURCES, GITLEAKS_SOURCE, STANDARDS_SOURCE)))
        texts = {
            source: (ROOT / source).read_text(encoding="utf-8")
            for source in (*SEMGREP_SOURCES, GITLEAKS_SOURCE, STANDARDS_SOURCE)  # Four files.
        }
        expected = {
            ANCHOR_SOURCE: len(test_regex_anchor_lint.TRACKED_SCAN_EXCEPTIONS),
            **{source: len(json.loads(texts[source])) for source in SEMGREP_SOURCES},
            GITLEAKS_SOURCE: len(tomllib.loads(texts[GITLEAKS_SOURCE]).get("allowlists", [])),
            STANDARDS_SOURCE: len(yaml.safe_load(texts[STANDARDS_SOURCE]).get("exceptions") or []),
        }
        self.assertEqual({source: len(entries) for source, entries in found.items()}, expected)

    def test_no_exception_is_inside_its_warning_window(self) -> None:
        """No tracked exception has expired or is inside its warning window today."""
        self.maxDiff = None
        entries = [entry for group in repository_dates().values() for entry in group]
        self.assertEqual(due_faults(entries, datetime.date.today()), [])


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests that the ADR index table in docs/adr/README.md agrees with the ADR records.

A record is a file in the top level of docs/adr whose name fullmatches
NNNN-slug.md (four digits, then a lowercase slug). Sub folders such as docs/adr/0001
hold attachments and are skipped; README.md is the index. check_index compares the
index text with a mapping of record file name to record text and returns a list of
problem strings, empty when they agree. It reports a record without an index row, an
index row without a record, a record linked by more than one row, duplicate row
numbers, rows out of ascending order and a row status outside Proposed, Accepted,
Deprecated and Superseded. For every record other than 0000-template.md it also
compares the row number (against the four digits of the file name), the date (first
YYYY-MM-DD on the "- **Date**:" line), the title (H1 text after "ADR-NNNN: ") and the
status (text after "- **Status**: ") with the first row that links the record, and
refuses a record status outside the same four values. For 0000-template.md only the
row number is compared, because its title, date and status are placeholders.
The index is read by allow-list: the exact header line, the exact separator line and
the row form "| [NNNN](NNNN-slug.md) | YYYY-MM-DD | title | Status |"; any other line
that starts with "|" is refused as an unknown row form. read_adr_dir reads the live
folder: a record-named symlink (to a file or to a folder) is kept as a record so that
read_bounded refuses it, and only a real folder with a record name is skipped; it also
refuses files above MAX_FILE_BYTES, more than MAX_ENTRIES entries and more than
MAX_RECORDS records. The tests cover the live folder plus in-memory positive, negative
and boundary cases.
"""
from __future__ import annotations

import pathlib
import re
import tempfile
import unittest
from collections import Counter
from collections.abc import Mapping
from itertools import islice
from typing import NamedTuple

if not pathlib.Path(__file__).is_absolute():
    raise ImportError(f"expected absolute __file__, got {__file__!r}")
ROOT = pathlib.Path(__file__).absolute().parent.parent
ADR_DIR = ROOT / "docs" / "adr"
INDEX_NAME = "README.md"
TEMPLATE_NAME = "0000-template.md"
MAX_FILE_BYTES = 1024 * 1024  # upper bound on one ADR file read from disk
MAX_RECORDS = 1000  # upper bound on records read or checked and on rows parsed from the index
MAX_ENTRIES = 5000  # upper bound on directory entries listed in the folder
STATUSES = ("Proposed", "Accepted", "Deprecated", "Superseded")
RECORD_NAME = re.compile(r"(\d{4})-[a-z0-9][a-z0-9-]*\.md")
HEADER_LINE = "| Number | Date | Title | Status |"
SEPARATOR_LINE = "| :--- | :--- | :--- | :--- |"
ROW = re.compile(
    r"\| \[(\d{4})\]\((\d{4}-[a-z0-9][a-z0-9-]*\.md)\) \| (\d{4}-\d{2}-\d{2}) \| ([^|]*[^| ]) \| ([A-Za-z]+) \|"
)
TITLE_LINE = re.compile(r"# ADR-\d{4}: (.*\S)")
STATUS_LINE = re.compile(r"- \*\*Status\*\*: (.*\S)")
DATE_LINE = re.compile(r"- \*\*Date\*\*: (.*)")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class Row(NamedTuple):
    """One parsed index row: number, link target, date, title, status and 1-based line number."""

    number: str
    target: str
    date: str
    title: str
    status: str
    line: int


def parse_index(text: str) -> tuple[list[Row], list[str]]:
    """Return (rows, problems) from the index text, accepting only the allow-listed table forms.

    Every line starting with "|" must be the header line, the separator line (after the
    header) or a row matching ROW; other such lines, a missing header, a missing
    separator and more than MAX_RECORDS rows are reported as problems. Lines that do not
    start with "|" are ignored.
    """
    rows: list[Row] = []
    problems: list[str] = []
    seen_header = False
    seen_separator = False
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.startswith("|"):
            continue
        match = ROW.fullmatch(line)
        if line == HEADER_LINE and not seen_header:
            seen_header = True
        elif line == SEPARATOR_LINE and seen_header and not seen_separator:
            seen_separator = True
        elif seen_separator and match is not None:
            if len(rows) >= MAX_RECORDS:
                problems.append(f"{INDEX_NAME}: more than {MAX_RECORDS} rows")
                break
            rows.append(Row(*match.groups(), number))
        else:
            problems.append(f"{INDEX_NAME}:{number}: unknown row form {line!r}")
    if not seen_header:
        problems.append(f"{INDEX_NAME}: table header line {HEADER_LINE!r} not found")
    elif not seen_separator:
        problems.append(f"{INDEX_NAME}: table separator line {SEPARATOR_LINE!r} not found")
    return rows, problems


def parse_record(name: str, text: str) -> tuple[dict[str, str], list[str]]:
    """Return (fields, problems) for one record: title, status and date taken from its text.

    The fields dict holds the keys title, status and date for each value found; the first
    matching line wins per key, and date is the first YYYY-MM-DD on the Date line. A
    missing H1 "# ADR-NNNN: title" line, a missing "- **Status**: " line, a status
    outside STATUSES, a missing "- **Date**: " line and a Date line without a YYYY-MM-DD
    are reported as problems naming the file.
    """
    fields: dict[str, str] = {}
    problems: list[str] = []
    for line in text.splitlines():
        for key, pattern in (("title", TITLE_LINE), ("status", STATUS_LINE), ("datetext", DATE_LINE)):
            match = pattern.fullmatch(line)
            if match is not None and key not in fields:
                fields[key] = match.group(1)
    if "title" not in fields:
        problems.append(f"{name}: no H1 line of the form '# ADR-NNNN: title'")
    if "status" not in fields:
        problems.append(f"{name}: no '- **Status**: ' line")
    elif fields["status"] not in STATUSES:
        problems.append(f"{name}: unknown status {fields['status']!r}, expected one of {', '.join(STATUSES)}")
    if "datetext" not in fields:
        problems.append(f"{name}: no '- **Date**: ' line")
    elif DATE.search(fields["datetext"]) is None:
        problems.append(f"{name}: no YYYY-MM-DD on the Date line")
    else:
        fields["date"] = DATE.search(fields["datetext"]).group(0)
    return fields, problems


def compare_row(name: str, row: Row, fields: Mapping[str, str]) -> list[str]:
    """Return the problems from comparing the row title, date and status with the record fields found."""
    problems: list[str] = []
    for key, row_value in (("title", row.title), ("date", row.date), ("status", row.status)):
        if key in fields and row_value != fields[key]:
            problems.append(f"{name}: index {key} {row_value!r} differs from record {key} {fields[key]!r}")
    return problems


def check_rows_alone(rows: list[Row]) -> list[str]:
    """Return problems visible in the rows alone: duplicate numbers, out-of-order rows, unknown statuses."""
    problems: list[str] = []
    counts = Counter(row.number for row in rows)
    for number, count in sorted(counts.items()):
        if count > 1:
            problems.append(f"{INDEX_NAME}: number {number} appears in {count} rows")
    for before, after in zip(rows, rows[1:]):
        if after.number < before.number:
            problems.append(f"{INDEX_NAME}:{after.line}: row {after.number} comes after row {before.number}, "
                            "rows must ascend")
    for row in rows:
        if row.status not in STATUSES:
            problems.append(f"{INDEX_NAME}:{row.line}: row {row.number} has unknown status {row.status!r}")
    return problems


def check_index(index_text: str, records: Mapping[str, str]) -> list[str]:
    """Return problem strings where the index text and the records (file name -> text) disagree.

    Empty list = they agree. More than MAX_RECORDS records is itself a problem and stops the
    per-record checks. A record linked by more than one row is a problem naming the file,
    the row count and the row lines; the per-record comparisons then use the first such
    row. See the module docstring for the full list of checks.
    """
    rows, problems = parse_index(index_text)
    problems.extend(check_rows_alone(rows))
    if len(records) > MAX_RECORDS:
        return problems + [f"more than {MAX_RECORDS} records"]
    by_target: dict[str, list[Row]] = {}
    for row in rows:
        by_target.setdefault(row.target, []).append(row)
        if row.target not in records:
            problems.append(f"{INDEX_NAME}:{row.line}: row {row.number} links {row.target}, which is not a record")
    for name in sorted(records):
        matches = by_target.get(name, [])
        if not matches:
            problems.append(f"{name}: no index row")
            continue
        if len(matches) > 1:
            lines = ", ".join(str(m.line) for m in matches)
            problems.append(f"{name}: linked by {len(matches)} index rows (lines {lines}), expected one")
        row = matches[0]
        if row.number != name[:4]:
            problems.append(f"{name}: index number {row.number!r} differs from file number {name[:4]!r}")
        if name == TEMPLATE_NAME:
            continue
        fields, record_problems = parse_record(name, records[name])
        problems.extend(record_problems)
        problems.extend(compare_row(name, row, fields))
    return problems


def read_bounded(path: pathlib.Path) -> str:
    """Return UTF-8 text of the regular, non-symlink file path, refusing files above MAX_FILE_BYTES.

    Raises ValueError for a symlink, a non-regular file or an oversized file, OSError on
    open or read failure and UnicodeDecodeError on invalid UTF-8.
    """
    if path.is_symlink():
        raise ValueError(f"{path.name}: symlink refused")
    if not path.is_file():
        raise ValueError(f"{path.name}: not a regular file")
    with path.open("rb") as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{path.name}: more than {MAX_FILE_BYTES} bytes")
    return data.decode("utf-8")


def read_adr_dir(folder: pathlib.Path) -> tuple[str, dict[str, str]]:
    """Return (index text, {record file name: text}) read from folder.

    Only top-level entries whose name fullmatches RECORD_NAME and that are not real
    directories are records. A symlink with a record name is a record whatever it points
    to (read_bounded then refuses it); every other entry, including real sub folders, is
    skipped. Raises ValueError for more than MAX_ENTRIES entries, more than MAX_RECORDS
    records, or a symlink or oversized file (via read_bounded), and OSError when the folder
    or a file cannot be read.
    """
    entries = list(islice(folder.iterdir(), MAX_ENTRIES + 1))
    if len(entries) > MAX_ENTRIES:
        raise ValueError(f"{folder.name}: more than {MAX_ENTRIES} entries")
    names = sorted(
        e.name for e in entries
        if RECORD_NAME.fullmatch(e.name) is not None and (e.is_symlink() or not e.is_dir())
    )
    if len(names) > MAX_RECORDS:
        raise ValueError(f"{folder.name}: more than {MAX_RECORDS} records")
    records = {name: read_bounded(folder / name) for name in names}
    return read_bounded(folder / INDEX_NAME), records


def make_record(number: str, title: str, status: str, date: str = "2026-01-02") -> str:
    """Return a minimal record text with the H1, Status and Date lines."""
    return f"# ADR-{number}: {title}\n\n- **Status**: {status}\n- **Date**: {date}\n- **Authors**: x\n"


def make_index(*rows: str) -> str:
    """Return an index text with the allow-listed header, separator and the given row lines."""
    return "\n".join(["# Index", "", HEADER_LINE, SEPARATOR_LINE, *rows, ""])


GOOD_ROW = "| [0001](0001-a.md) | 2026-01-02 | Alpha | Proposed |"
SECOND_ROW = "| [0002](0002-b.md) | 2026-01-02 | Beta | Proposed |"
TEMPLATE_ROW = "| [0000](0000-template.md) | 2026-09-11 | ADR template | Accepted |"
GOOD_RECORDS = {"0001-a.md": make_record("0001", "Alpha", "Proposed")}


class Positive(unittest.TestCase):
    """Cases where index and records agree."""

    def test_live_index_agrees_with_records(self) -> None:
        """docs/adr/README.md agrees with the records in docs/adr and lists at least one row."""
        index, records = read_adr_dir(ADR_DIR)
        self.assertEqual(check_index(index, records), [])
        self.assertGreater(len(parse_index(index)[0]), 0)

    def test_clean_pair_passes(self) -> None:
        """A one-row index and its matching record produce no problem."""
        self.assertEqual(check_index(make_index(GOOD_ROW), GOOD_RECORDS), [])

    def test_template_and_record_pass_together(self) -> None:
        """A template row plus a record row, in ascending order, produce no problem."""
        records = {**GOOD_RECORDS, TEMPLATE_NAME: "# ADR-0000: Title of Decision\n"}
        self.assertEqual(check_index(make_index(TEMPLATE_ROW, GOOD_ROW), records), [])


class Negative(unittest.TestCase):
    """Cases where index and records disagree or the index form is refused."""

    def problems(self, index: str, records: Mapping[str, str] = GOOD_RECORDS) -> str:
        """Return the problems of check_index joined by newlines, requiring at least one."""
        found = check_index(index, records)
        self.assertTrue(found)
        return "\n".join(found)

    def test_status_mismatch_names_file_and_both_values(self) -> None:
        """Row Proposed against record Accepted names the file, Proposed and Accepted."""
        records = {"0001-a.md": make_record("0001", "Alpha", "Accepted")}
        message = self.problems(make_index(GOOD_ROW), records)
        for part in ("0001-a.md", "'Proposed'", "'Accepted'"):
            self.assertIn(part, message)

    def test_missing_row(self) -> None:
        """A record without an index row is reported."""
        self.assertIn("0001-a.md: no index row", self.problems(make_index()))

    def test_dangling_row(self) -> None:
        """A row linking a file that is not a record is reported."""
        self.assertIn("0002-b.md, which is not a record", self.problems(make_index(GOOD_ROW, SECOND_ROW)))

    def test_title_mismatch(self) -> None:
        """A row title differing from the H1 text is reported."""
        row = GOOD_ROW.replace("Alpha", "Gamma")
        self.assertIn("index title 'Gamma' differs from record title 'Alpha'", self.problems(make_index(row)))

    def test_date_mismatch(self) -> None:
        """A row date differing from the Date line is reported."""
        row = GOOD_ROW.replace("2026-01-02", "2026-01-03")
        self.assertIn("index date '2026-01-03' differs from record date '2026-01-02'", self.problems(make_index(row)))

    def test_number_mismatch(self) -> None:
        """A row number differing from the file digits is reported."""
        row = GOOD_ROW.replace("[0001]", "[0002]")
        self.assertIn("index number '0002' differs from file number '0001'", self.problems(make_index(row)))

    def test_duplicate_number(self) -> None:
        """Two rows with the same number are reported."""
        records = {**GOOD_RECORDS, "0001-b.md": make_record("0001", "Beta", "Proposed")}
        row = "| [0001](0001-b.md) | 2026-01-02 | Beta | Proposed |"
        self.assertIn("number 0001 appears in 2 rows", self.problems(make_index(GOOD_ROW, row), records))

    def test_unknown_status_value_in_record(self) -> None:
        """A record status outside the allow-list is refused naming file and value."""
        records = {"0001-a.md": make_record("0001", "Alpha", "Accepted | Proposed")}
        message = self.problems(make_index(GOOD_ROW.replace("Proposed", "Accepted")), records)
        self.assertIn("0001-a.md: unknown status 'Accepted | Proposed'", message)

    def test_unknown_status_value_in_row(self) -> None:
        """A row status outside the allow-list is refused."""
        row = GOOD_ROW.replace("Proposed", "Draft")
        self.assertIn("unknown status 'Draft'", self.problems(make_index(row)))

    def test_unknown_row_form(self) -> None:
        """A table line that is not the header, separator or row form is refused."""
        message = self.problems(make_index(GOOD_ROW, "| [0002](0002-b.md) | 2026-01-02 | Beta |"))
        self.assertIn("unknown row form", message)

    def test_out_of_order_rows(self) -> None:
        """Rows with descending numbers are reported."""
        records = {**GOOD_RECORDS, "0002-b.md": make_record("0002", "Beta", "Proposed")}
        self.assertIn("rows must ascend", self.problems(make_index(SECOND_ROW, GOOD_ROW), records))

    def test_missing_header(self) -> None:
        """An index without the header line is reported."""
        self.assertIn("table header line", self.problems("# Index\n\n" + GOOD_ROW + "\n"))

    def test_symlink_refused(self) -> None:
        """read_bounded refuses a symlink."""
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "t.md"
            target.write_text("x", encoding="utf-8")
            link = pathlib.Path(tmp) / "l.md"
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                read_bounded(link)

    def test_two_rows_for_one_record(self) -> None:
        """Two index rows linking one record produce a problem naming the file and the row count."""
        dup = "| [0002](0001-a.md) | 2026-01-03 | Beta | Accepted |"
        problems = check_index(make_index(GOOD_ROW, dup), GOOD_RECORDS)
        self.assertTrue(any("0001-a.md" in p and "2 index rows" in p for p in problems), problems)

    def test_record_named_symlink_to_directory_refused(self) -> None:
        """read_adr_dir refuses a record-named symlink that points to a directory."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            (folder / INDEX_NAME).write_text("x", encoding="utf-8")
            (folder / "sub").mkdir()
            (folder / "0002-linked.md").symlink_to(folder / "sub", target_is_directory=True)
            with self.assertRaises(ValueError):
                read_adr_dir(folder)


class Boundary(unittest.TestCase):
    """Edge cases of the parsers and of the folder reader."""

    def test_two_line_date_uses_first_date(self) -> None:
        """A Date line followed by a continuation line yields the first YYYY-MM-DD."""
        text = ("# ADR-0001: Alpha\n\n- **Status**: Accepted\n"
                "- **Date**: 2026-11-30 (proposed and accepted; accepted with the adoption\n"
                "  change in `tools/ge_mcp/`)\n- **Authors**: x\n")
        row = "| [0001](0001-a.md) | 2026-11-30 | Alpha | Accepted |"
        self.assertEqual(check_index(make_index(row), {"0001-a.md": text}), [])

    def test_template_status_not_compared(self) -> None:
        """The template placeholder status, date and title raise no problem."""
        text = "# ADR-0000: Title of Decision\n- **Status**: Proposed | Accepted\n- **Date**: YYYY-MM-DD\n"
        self.assertEqual(check_index(make_index(TEMPLATE_ROW), {TEMPLATE_NAME: text}), [])

    def test_template_without_row(self) -> None:
        """The template still needs an index row."""
        self.assertIn(f"{TEMPLATE_NAME}: no index row", check_index(make_index(), {TEMPLATE_NAME: "x"}))

    def test_attachment_folder_ignored(self) -> None:
        """read_adr_dir skips sub folders, even one named like a record, and non-record files."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            (folder / INDEX_NAME).write_text(make_index(GOOD_ROW), encoding="utf-8")
            (folder / "0001-a.md").write_text(GOOD_RECORDS["0001-a.md"], encoding="utf-8")
            (folder / "0001").mkdir()
            (folder / "0002-dir.md").mkdir()
            (folder / "notes.txt").write_text("x", encoding="utf-8")
            index, records = read_adr_dir(folder)
        self.assertEqual(sorted(records), ["0001-a.md"])
        self.assertEqual(check_index(index, records), [])

    def test_record_without_status_line(self) -> None:
        """A record with no Status line is reported naming the file."""
        text = "# ADR-0001: Alpha\n- **Date**: 2026-01-02\n"
        found = check_index(make_index(GOOD_ROW), {"0001-a.md": text})
        self.assertIn("0001-a.md: no '- **Status**: ' line", found)

    def test_empty_table(self) -> None:
        """A header and separator with no rows and no records produce no problem."""
        self.assertEqual(check_index(make_index(), {}), [])

    def test_oversized_file_refused(self) -> None:
        """read_bounded refuses a file above MAX_FILE_BYTES."""
        with tempfile.TemporaryDirectory() as tmp:
            big = pathlib.Path(tmp) / "big.md"
            big.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
            with self.assertRaises(ValueError):
                read_bounded(big)


if __name__ == "__main__":
    unittest.main()

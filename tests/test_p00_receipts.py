# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for the P00 reuse receipts and their summary page.

Checks every JSON file under docs/p00/receipts against the receipt template,
the module registry and the published issue snapshots under docs/p00/issues,
and checks that the tables in docs/p00/reuse-audit.md match the receipts, the
audited screening breakdown and the comparison classes of REUSE-FIRST.md.
Planted defects show that each check fails when it should. Planted private
values are assembled at run time, so no line of this file holds one whole.
"""

from __future__ import annotations

import collections
import copy
import hashlib
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECEIPTS = ROOT / "docs" / "p00" / "receipts"
SNAPSHOTS = ROOT / "docs" / "p00" / "issues"
RUNS = ROOT / "docs" / "p00" / "runs"
DOC = ROOT / "docs" / "p00" / "reuse-audit.md"
TEMPLATE = ROOT / "handoff" / "registries" / "reuse-receipt-template.json"
MODULES = ROOT / "handoff" / "registries" / "modules.json"
REUSE_FIRST = ROOT / "handoff" / "controller" / "REUSE-FIRST.md"

DECISIONS = frozenset({"reuse", "adapt", "external_reference", "reject", "unknown"})
NEEDS_MODULE = frozenset({"reuse", "adapt", "external_reference"})
EXPECTED_STEMS = frozenset({
    "incumbent-autodrive", "incumbent-courseplay", "lusoris__rhizomorph", "plurano__amussis",
    "plurano__cistula", "tekmora__epitrop", "vidiko__alveus",
})
TOTAL_RECEIPTS = 14
MAX_RECEIPTS = 64
MAX_LOGS = 64
MAX_LIST = 1000
MAX_SNAPSHOT_LINES = 2000
COMMIT = re.compile(r"[0-9a-f]{40}")
ISSUE_ROW = re.compile(r"issues\.tsv:([1-9][0-9]*)")
FILE_ROW = re.compile(r"[\w./@+-]+:[1-9][0-9]*(?:-[1-9][0-9]*)?")
SNAPSHOT_HEADER = "number\tstate\tcomments\tcreated"
SNAPSHOT_ROW = re.compile(r"([1-9][0-9]*)\t(open|closed)\t([0-9]+)\t([0-9]{4}-[0-9]{2}-[0-9]{2})")
SNAPSHOT_BLANKS = {"incumbent-autodrive": (68,), "incumbent-courseplay": ()}
SNAPSHOT_TOTALS = re.compile(r"The snapshots hold all ([0-9]+) and ([0-9]+) issues fetched on")
LICENCE = re.compile(r"[A-Za-z0-9.+-]+")
RAN_AND_PASSED = re.compile(
    r"(.+?) \(([\w./@+-]+:[1-9][0-9]*)\): passed \(([1-9][0-9]*) tests?\), "
    r"log (runs/[\w.-]+\.log) sha256:([0-9a-f]{64})"
)
NEVER_PUBLISH = re.compile(
    r"7656119[0-9]{10}"
    r"|/home/[^\s/]+|/Users/[^\s/]+|(?<![A-Za-z0-9])(?i:[a-z]:[\\/]+users[\\/]+)"
    r"|(?i:%userprofile%)|(?i:steamuser)"
    r"|(?<![\w~/.-])~/|\$\{?HOME\b|(?<![\w.:/-])/root(?:/|\b)"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+"
)
DECISION_ROW = re.compile(
    r"\| `([\w.-]+/[\w.-]+)` \| `([0-9a-f]{40})` \| ([^|]+?) \| (\w+) \| ([^|]+?) \| [^|]+ \|"
)
CLUSTER_ROW = re.compile(
    r"\| (\w+) \| `(\w+)` \| ([0-9]+) \| ([0-9]+) \| ([0-9, ]+) \| [^|]+ \|"
)
COVERAGE_ROW = re.compile(r"\| (M[0-9]{2}) [^|]+ \| ([^|]+) \|")
UNCOVERED = re.compile(r"^No fleet candidate in a published receipt: ((?:M[0-9]{2}, )*M[0-9]{2})\.$", re.M)
TABLE_DELIMITER_CELL = re.compile(r":?-+:?")
ORG_ROW = re.compile(r"\| ([^|]+?) \| ([0-9]+) \| ([0-9]+) \|")
VERDICT_ROW = re.compile(r"\| ([^|]+?) \([^|)]*\) \| ([0-9]+) \| ([0-9]+) \|")
HELD_ROW = re.compile(r"\| ([^|]+?) \| ([0-9]+) \| ([0-9]+) \| ([0-9]+) \|")
COUNT_ROW = re.compile(r"\| `([^|`]+)` \| ([0-9]+) \|")
CLASS_ROW = re.compile(r"\| ([^|]+?) \| (compared|partial|not compared) \| ([^|]+) \|")
# The audited breakdown behind the page's count tables, recounted on 2026-11-30: organisation
# counts from `gh repo list` per visibility, verdicts from the withheld screening file, held-back
# counts from the withheld receipts. A recount that changes them updates these and the page.
SCREENED_ORGS = {"lusoris": (21, 26), "plurano": (11, 7), "tekmora": (9, 11), "vidiko": (10, 2)}
SCREENING_VERDICTS = {"deep": (10, 4), "reject": (39, 31), "unknown": (2, 11)}
HELD_BACK = {"public": (2, 0, 1), "private": (3, 1, 0)}
ORG_HEADING = "| Organisation | Public | Private |"
VERDICT_HEADING = "| Screening verdict | Public | Private |"
HELD_HEADING = "| Visibility | reject | external_reference | unknown |"
COUNT_HEADING = "| Decision | Receipts |"
CLASS_HEADING = "| Class | Status | Source or next step |"
DECISION_HEADING = "| Repository | Commit | Modules | Decision | Licence | Why |"
CLUSTER_HEADING = "| Incumbent | Cluster | Issues | Open | Issue numbers | Pain point |"
COVERAGE_HEADING = "| Module | Reference in a published receipt |"
CANDIDATES_SECTION = "## How candidates were found"
DECISIONS_SECTION = "## Decisions"
COVERAGE_SECTION = "## Module coverage"
CLASSES_SECTION = "## Comparison classes"
INCUMBENTS_SECTION = "## Incumbent acceptance targets"
UNRESOLVED_SECTION = "## Unresolved"
# Each "Compare alternatives" item of REUSE-FIRST.md and the page classes it stands for.
REUSE_FIRST_CLASSES = {
    "existing user implementation": ("existing user implementation",),
    "native documented functionality": ("native documented functionality",),
    "AD, CP, forks and installed mods": (
        "AutoDrive and Courseplay", "forks of AutoDrive and Courseplay", "installed mods"),
    "established external references": ("established external references",),
    "clean new implementation only for justified gaps": ("clean new implementation",),
}
COMPARE_LINE = re.compile(r"^- Compare alternatives: ([^.\n]+)\.", re.M)
WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
STATUS_PARTIAL = "Status: partial, not yet the reuse gate."
INCUMBENTS = {"AutoDrive": "incumbent-autodrive", "Courseplay": "incumbent-courseplay"}


def joined(*parts: str) -> str:
    """Assemble a planted value at run time, so no line of this file holds it whole."""
    return "".join(parts)


def word(n: int) -> str:
    """Spell a small count as the page does; larger counts stay digits."""
    return WORDS[n] if 0 <= n < len(WORDS) else str(n)


def flat(text: str) -> str:
    """Return page text with every run of whitespace, line breaks included, as one space."""
    return " ".join(text.split())


def unique_object(pairs: list) -> dict:
    """Build a JSON object, refusing a key that appears twice."""
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate key: {key}")
        out[key] = value
    return out


def load_json(path: pathlib.Path):
    """Read one JSON file with duplicate keys refused."""
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def receipts() -> dict:
    """Return {file stem: receipt} for every published receipt."""
    files = sorted(RECEIPTS.glob("*.json"))
    if not files or len(files) > MAX_RECEIPTS:
        raise ValueError(f"expected 1 to {MAX_RECEIPTS} receipts, found {len(files)}")
    return {path.stem: load_json(path) for path in files}


def run_logs() -> dict:
    """Return {"runs/<name>.log": sha256} for every committed candidate test log; empty when none."""
    if not RUNS.is_dir():
        return {}
    files = sorted(RUNS.glob("*.log"))
    if len(files) > MAX_LOGS:
        raise ValueError(f"more than {MAX_LOGS} test logs under {RUNS.name}/")
    return {f"runs/{path.name}": hashlib.sha256(path.read_bytes()).hexdigest() for path in files}


def read_snapshot(stem: str) -> list:
    """Return the lines of one published issue snapshot (LF only, final LF required), line 1 first."""
    text = (SNAPSHOTS / f"{stem}.tsv").read_text(encoding="utf-8")
    if "\r" in text or not text.endswith("\n"):
        raise ValueError(f"snapshot {stem}: CR present or final LF missing")
    lines = text[:-1].split("\n")
    if len(lines) > MAX_SNAPSHOT_LINES:
        raise ValueError(f"snapshot {stem}: more than {MAX_SNAPSHOT_LINES} lines")
    return lines


def set_problems(recs: dict) -> list:
    """Problems with the set of published receipt files."""
    if set(recs) == EXPECTED_STEMS:
        return []
    return [f"published receipts differ from the expected set: missing {sorted(EXPECTED_STEMS - set(recs))}, "
            f"extra {sorted(set(recs) - EXPECTED_STEMS)}"]


def licence(rec: dict) -> str:
    """Return the SPDX identifier that starts a receipt's licence field, or an empty string."""
    field = rec.get("license_and_provenance")
    hit = LICENCE.match(field) if isinstance(field, str) else None
    return hit.group(0) if hit else ""


def clusters_of(rec: dict) -> list:
    """Return the incumbent issue clusters of one receipt."""
    found = rec.get("benchmark_receipts")
    if not isinstance(found, list):
        return []
    return [c for c in found[:MAX_LIST] if isinstance(c, dict) and "cluster" in c]


def numbers_of(cluster: dict) -> list:
    """Return a cluster's issue numbers, or an empty list when they are not a list."""
    numbers = cluster.get("issue_numbers")
    return numbers if isinstance(numbers, list) else []


def type_problems(rec: dict, template: dict) -> list:
    """Each field has its template type, for every receipt: a list, a string, or a string or null where
    the template holds null. List items are strings, except benchmark entries, which are objects."""
    out = []
    for key, proto in template.items():
        if key not in rec:
            continue
        value = rec[key]
        if isinstance(proto, list):
            item = dict if key == "benchmark_receipts" else str
            if not isinstance(value, list) or len(value) > MAX_LIST or not all(isinstance(v, item) for v in value):
                out.append(f"{key} must be a list of at most {MAX_LIST} {item.__name__} items")
        elif proto is None or isinstance(proto, str):
            if not isinstance(value, str) and not (proto is None and value is None):
                out.append(f"{key} must be a string{' or null' if proto is None else ''}")
        else:
            out.append(f"template field {key} has a type this test does not check")
    rows = rec.get("files_and_lines")
    if isinstance(rows, list) and not all(isinstance(r, str) and FILE_ROW.fullmatch(r) for r in rows[:MAX_LIST]):
        out.append("files_and_lines rows must be <path>:<line> or <path>:<first>-<last>")
    return out


def reuse_problems(rec: dict, logs: dict) -> list:
    """A reuse receipt needs a test command that ran and passed, its log committed under runs/, and that
    log's sha256; text that says the command was not run never counts."""
    if rec.get("decision") != "reuse":
        return []
    tests = rec.get("test_commands_and_results")
    for entry in (tests if isinstance(tests, list) else [])[:MAX_LIST]:
        hit = RAN_AND_PASSED.fullmatch(entry) if isinstance(entry, str) and "not run" not in entry else None
        if hit and logs.get(hit.group(4)) == hit.group(5):
            return []
    return ["decision reuse needs a test command that ran and passed, with its log under runs/ and its sha256"]


def identity_problems(rec: dict, stem: str) -> list:
    """Problems with candidate_id and repo against the file name."""
    out = []
    if rec.get("candidate_id") != "P00-" + stem.replace("__", "-"):
        out.append(f"candidate_id {rec.get('candidate_id')!r} does not match file {stem}")
    repo = rec.get("repo")
    if stem.startswith("incumbent-"):
        if not isinstance(repo, str) or repo.count("/") != 1:
            out.append(f"incumbent repo {repo!r} is not owner/name")
    elif repo != stem.replace("__", "/"):
        out.append(f"repo {repo!r} does not match file {stem}")
    return out


def cluster_problems(rec: dict) -> list:
    """Problems with incumbent issue clusters and their snapshot rows; numbers must be exact integers."""
    clusters = clusters_of(rec)
    out = []
    names = [repr(c["cluster"]) for c in clusters]
    if len(set(names)) != len(names):
        out.append("a cluster name appears twice")
    for c in clusters:
        numbers = c.get("issue_numbers")
        if not isinstance(numbers, list) or not all(type(n) is int and n > 0 for n in numbers):
            out.append(f"cluster {c['cluster']}: issue_numbers must be positive integers")
            continue
        if len(set(numbers)) != len(numbers) or type(c.get("count")) is not int or c["count"] != len(numbers):
            out.append(f"cluster {c['cluster']}: count {c.get('count')!r} != {len(set(numbers))} distinct issues")
        opened = c.get("open_count")
        if type(opened) is not int or not 0 <= opened <= len(numbers):
            out.append(f"cluster {c['cluster']}: open_count {opened!r} is not an integer in 0..{len(numbers)}")
    if clusters:
        rows = rec.get("files_and_lines")
        cited = sum(len(numbers_of(c)) for c in clusters)
        shaped = isinstance(rows, list) and all(isinstance(r, str) and ISSUE_ROW.fullmatch(r) for r in rows)
        if not shaped or len(rows) != cited:
            out.append(f"files_and_lines must be {cited} issues.tsv:<line> rows, one per cited issue")
        elif len(set(rows)) != len(rows):
            out.append("files_and_lines repeats a row")
    return out


def snapshot_states(rec: dict, lines: list) -> tuple:
    """Return ({issue number: state} for the receipt's rows, problems) from a published snapshot."""
    states, out = {}, []
    rows = rec.get("files_and_lines")
    for row in (rows if isinstance(rows, list) else [])[:MAX_LIST]:
        hit = ISSUE_ROW.fullmatch(row) if isinstance(row, str) else None
        line = int(hit.group(1)) if hit else 0
        parsed = SNAPSHOT_ROW.fullmatch(lines[line - 1]) if 2 <= line <= len(lines) else None
        if not parsed:
            out.append(f"row {row!r} is not an issue line of the snapshot")
        elif int(parsed.group(1)) in states:
            out.append(f"two rows name issue {parsed.group(1)}")
        else:
            states[int(parsed.group(1))] = parsed.group(2)
    return states, out


def snapshot_problems(rec: dict, lines: list) -> list:
    """Problems between an incumbent receipt and its published issue snapshot."""
    if not lines or lines[0] != SNAPSHOT_HEADER:
        return ["snapshot line 1 is not the header number, state, comments, created"]
    out = []
    hit = NEVER_PUBLISH.search("\n".join(lines))
    if hit:
        out.append(f"never-publish value of length {len(hit.group(0))} in the snapshot")
    states, problems = snapshot_states(rec, lines)
    out += problems
    clusters = clusters_of(rec)
    cited = {n for c in clusters for n in numbers_of(c) if type(n) is int}
    if set(states) != cited:
        out.append(f"snapshot rows name {len(set(states) - cited)} uncited issues "
                   f"and miss {len(cited - set(states))} cited ones")
    for c in clusters:
        numbers = [n for n in numbers_of(c) if type(n) is int]
        if not set(numbers) <= set(states):
            continue
        opened = sum(1 for n in set(numbers) if states[n] == "open")
        if c.get("open_count") != opened:
            out.append(f"cluster {c['cluster']}: open_count {c.get('open_count')!r} != {opened} open in the snapshot")
    return out


def snapshot_totals(text: str) -> dict:
    """Return issue totals by incumbent stem when the Incumbent acceptance targets section states them once."""
    hits = SNAPSHOT_TOTALS.findall(flat(text))
    return dict(zip(INCUMBENTS.values(), (int(n) for n in hits[0]))) if len(hits) == 1 else {}


def snapshot_shape_problems(lines: list, total: int | None, blanks: tuple | None) -> list:
    """Check all snapshot rows for shape, unique issues, ordering and documented blank lines.

    Compare the issue count when the Incumbent acceptance targets section supplies a total.
    """
    if not lines or lines[0] != SNAPSHOT_HEADER:
        return ["snapshot line 1 is not the header number, state, comments, created"]
    out, keys = [], []
    for index, line in enumerate(lines[1:MAX_SNAPSHOT_LINES], start=2):
        hit = SNAPSHOT_ROW.fullmatch(line) if line else None
        if hit:
            keys.append((-int(hit.group(3)), int(hit.group(1))))
        elif line:
            out.append(f"snapshot line {index} is not number, state, comments, created")
    found = tuple(index for index, line in enumerate(lines, start=1) if not line)
    if found != blanks:
        out.append(f"blank snapshot lines {found} are not the documented {blanks}")
    if len({n for _, n in keys}) != len(keys):
        out.append("the snapshot names an issue twice")
    if keys != sorted(keys):
        out.append("the snapshot is not sorted by comment count, then issue number")
    if total is not None and len(keys) != total:
        out.append(f"the snapshot holds {len(keys)} issues, Incumbent acceptance targets states {total}")
    return out


def receipt_problems(rec: dict, stem: str, template: dict, modules: set, logs: dict) -> list:
    """Return every problem found in one receipt; empty means it passes."""
    out = [f"missing key: {k}" for k in template if k not in rec]
    out += [f"extra key: {k}" for k in rec if k not in template]
    out += type_problems(rec, template)
    if rec.get("schema") != "handoff-v1":
        out.append(f"schema {rec.get('schema')!r} is not handoff-v1")
    if rec.get("decision") not in DECISIONS:
        out.append(f"decision {rec.get('decision')!r} not in {sorted(DECISIONS)}")
    if not isinstance(rec.get("commit"), str) or not COMMIT.fullmatch(rec["commit"]):
        out.append(f"commit {rec.get('commit')!r} is not 40 lowercase hex digits")
    ids = rec.get("module_ids")
    if not isinstance(ids, list) or any(not isinstance(m, str) or m not in modules for m in ids):
        out.append(f"module_ids {ids!r} not all in modules.json")
    elif rec.get("decision") in NEEDS_MODULE and not ids:
        out.append(f"decision {rec.get('decision')} names no module")
    out += reuse_problems(rec, logs)
    for key in ("license_and_provenance", "reviewer"):
        if not isinstance(rec.get(key), str) or not rec[key].strip():
            out.append(f"{key} is empty")
    hit = NEVER_PUBLISH.search(json.dumps(rec, ensure_ascii=False))
    if hit:
        out.append(f"never-publish value of length {len(hit.group(0))}")
    return out + identity_problems(rec, stem) + cluster_problems(rec)


def next_section(lines: list[str], start: int) -> int:
    """Return the index of the next line starting with '## ', or the line count at EOF."""
    return next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))


def section(lines: list[str], heading: str) -> tuple:
    """Return the body under one exact level-2 heading line, or a finding with its occurrence count."""
    count = lines.count(heading)
    if count != 1:
        return None, [f"expected one section heading {heading!r}, found {count}"]
    start = lines.index(heading) + 1
    return "\n".join(lines[start:next_section(lines, start)]), []


def decision_problems(body: str, recs: dict) -> list:
    """Check the Decisions section's repository rows against the receipts, with full commits and licences."""
    want = {
        r["repo"]: (r["commit"], ", ".join(r["module_ids"]) or "none", r["decision"], licence(r))
        for r in recs.values()
    }
    rows, out = table_rows(body, "decision", DECISION_HEADING, DECISION_ROW, set(want))
    out += [f"decision row differs: {repo} {values} != {want[repo]}"
            for repo, values in rows if values != want[repo]]
    return out


def expected_clusters(recs: dict) -> list:
    """Return each cluster label pair and its expected counts and issue numbers from the receipts."""
    return [((label, c["cluster"]), (c.get("count"), c.get("open_count"), tuple(numbers_of(c))))
            for label, stem in INCUMBENTS.items() for c in clusters_of(recs.get(stem, {}))]


def cluster_row_problems(body: str, recs: dict) -> list:
    """Check the Incumbent acceptance targets table against the cluster receipts."""
    expected = expected_clusters(recs)
    want = dict(expected)
    rows, out = table_rows(body, "incumbent cluster", CLUSTER_HEADING, CLUSTER_ROW, set(want))
    for (incumbent, cluster), (count, opened, numbers) in rows:
        nums = tuple(int(n) for n in numbers.replace(" ", "").split(",") if n)
        if (int(count), int(opened), nums) != want[incumbent, cluster]:
            out.append(f"incumbent cluster row differs from receipt: {incumbent} {cluster}")
    if len(expected) != len(want):
        out.append("the receipts name an incumbent cluster twice")
    return out


def coverage_problems(body: str, recs: dict, modules: set) -> list:
    """Check the Module coverage table and its uncovered list against the fleet receipts."""
    want = collections.defaultdict(set)
    for stem, rec in recs.items():
        if not stem.startswith("incumbent-"):
            for module in rec.get("module_ids") or []:
                want[module].add(rec.get("repo"))
    rows, out = table_rows(body, "module coverage", COVERAGE_HEADING, COVERAGE_ROW, set(want))
    out += [f"module coverage row differs: {module}" for module, (cell,) in rows
            if want[module] != set(re.findall(r"`([\w.-]+/[\w.-]+)`", cell))]
    gaps = ", ".join(sorted(modules - set(want)))
    if UNCOVERED.findall(body) != [gaps]:
        out.append(f"uncovered module list is not: {gaps}")
    return out


def delimiter_cell_count(line: str) -> int:
    """Count the delimiter cells, allowing optional outer pipes, or return zero for an invalid delimiter."""
    cells = line.strip().removeprefix("|").removesuffix("|").split("|")
    return len(cells) if all(TABLE_DELIMITER_CELL.fullmatch(cell.strip()) for cell in cells) else 0


def malformed_row_labels(line: str, pattern: re.Pattern) -> tuple:
    """Return a malformed row's diagnostic label and the label used for presence checks."""
    first, _, rest = line.strip().removeprefix("|").partition("|")
    first = first.strip().strip("`")
    if pattern is CLUSTER_ROW:
        pair = first, rest.partition("|")[0].strip().strip("`")
        return pair, pair
    if pattern is COVERAGE_ROW:
        module = first.split(maxsplit=1)[0] if first else ""
        return module, module
    return first, first.partition(" (")[0] if pattern is VERDICT_ROW else first


def table_rows(text: str, name: str, heading: str, pattern: re.Pattern, labels: set) -> tuple:
    """Find one table heading in the supplied text, then check its delimiter and rows up to a blank line or EOF.

    Every body line must match the row pattern. This is stricter than GFM, which can end a table
    at the start of another block. Return every parsed row with an expected label, keeping repeats.
    Cluster labels pair the incumbent with the cluster name. Check label presence and repetition
    even when a row is malformed.
    """
    lines = text.splitlines()
    heading_count = lines.count(heading)
    if heading_count != 1:
        return [], [f"{name} table: expected one heading {heading!r}, found {heading_count}"]
    start = lines.index(heading) + 1
    width = heading.count("|") - 1
    if start == len(lines) or delimiter_cell_count(lines[start]) != width:
        return [], [f"{name} table: expected a {width}-cell delimiter row immediately after the heading"]
    rows, out, seen = [], [], set()
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if not line.strip():
            break
        hit = pattern.fullmatch(line)
        if not hit:
            display, label = malformed_row_labels(line, pattern)
            out.append(f"{name} table: malformed row for {display!r}")
        elif pattern is CLUSTER_ROW:
            incumbent, cluster, *values = hit.groups()
            label = incumbent, cluster
        else:
            label, *values = hit.groups()
        if hit:
            if label in labels:
                rows.append((label, tuple(values)))
            else:
                out.append(f"{name} table: unexpected label {label!r}")
        if label:
            if label in seen:
                out.append(f"{name} table: repeated label {label!r}")
            seen.add(label)
    out += [f"{name} table: missing label {label!r}" for label in sorted(labels - seen)]
    return rows, out


def count_table(text: str, name: str, heading: str, pattern: re.Pattern, want: dict) -> tuple:
    """Check every parsed count row before returning counts by expected label and findings."""
    rows, out = table_rows(text, name, heading, pattern, set(want))
    counts_by_row = [(label, tuple(map(int, cells))) for label, cells in rows]
    out += [f"{name} table: {label!r} counts {counts} differ from {want[label]}"
            for label, counts in counts_by_row if counts != want[label]]
    return dict(counts_by_row), out


def count_problems(text: str, candidates: str | None, recs: dict) -> tuple:
    """Check the page-wide count tables and held-back prose in How candidates were found.

    Return the findings and the reported unknown counts.
    """
    total = tuple(sum(v[i] for v in SCREENED_ORGS.values()) for i in (0, 1))
    _, out = count_table(text, "organisation", ORG_HEADING, ORG_ROW, {**SCREENED_ORGS, "Total": total})
    verdicts, problems = count_table(text, "screening verdict", VERDICT_HEADING, VERDICT_ROW, SCREENING_VERDICTS)
    out += problems
    _, problems = count_table(text, "held-back", HELD_HEADING, HELD_ROW, HELD_BACK)
    out += problems
    if tuple(sum(v[i] for v in SCREENING_VERDICTS.values()) for i in (0, 1)) != total:
        out.append("screening verdicts do not add up to the organisation totals")
    if sum(map(sum, HELD_BACK.values())) != TOTAL_RECEIPTS - len(recs):
        out.append(f"held-back counts do not add up to {TOTAL_RECEIPTS} minus {len(recs)} published")
    public, private = (sum(HELD_BACK[k]) for k in ("public", "private"))
    stated = f"{word(public)} cover public repositories and {word(private)} cover private ones"
    if candidates is not None and stated not in flat(candidates):
        out.append(f"the How candidates were found section does not state: {stated}")
    counts = collections.Counter(r.get("decision") for r in recs.values())
    _, problems = count_table(text, "published decision", COUNT_HEADING, COUNT_ROW,
                              {decision: (counts[decision],) for decision in DECISIONS})
    return out + problems, verdicts.get("unknown", (0, 0))


def reuse_first_problems(reuse_first: str) -> list:
    """The "Compare alternatives" items of REUSE-FIRST.md are exactly the keys of REUSE_FIRST_CLASSES."""
    lines = COMPARE_LINE.findall(reuse_first)
    items = lines[0].split("; ") if len(lines) == 1 else []
    if len(items) != len(set(items)) or set(items) != set(REUSE_FIRST_CLASSES):
        return [f"REUSE-FIRST comparison items {items} differ from REUSE_FIRST_CLASSES; update it and the page"]
    return []


def unresolved_items(body: str) -> list[str]:
    """Return Unresolved's top-level dash items through their first blank line, with whitespace folded."""
    items = []
    for item in ("\n" + body).split("\n- ")[1:]:
        lines = item.splitlines()
        end = next((i for i in range(len(lines)) if not lines[i].strip()), len(lines))
        items.append(flat("\n".join(lines[:end])))
    return items


def class_sentence_problems(lead: str, unresolved: str | None, got: dict) -> list:
    """Check the class counts stated in the lead and in the Unresolved list, when available."""
    count = collections.Counter(got.values())
    done, part, none = count["compared"], count["partial"], count["not compared"]
    compared = "None" if done == 0 else word(done).capitalize()
    partial = f"{word(part)} {'is' if part == 1 else 'are'} partial"
    short_answer = (
        f"{compared} of the {word(len(got))} comparison classes in REUSE-FIRST {'is' if done < 2 else 'are'} "
        f"fully compared; {partial}"
    )
    pending = (f"{word(none).capitalize()} comparison {'class is' if none == 1 else 'classes are'} not compared "
               f"and {partial}")
    out = []
    if short_answer not in flat(lead):
        out.append(f"the lead does not state: {short_answer}")
    if unresolved is not None and not any(pending in item for item in unresolved_items(unresolved)):
        out.append(f"the Unresolved list does not state: {pending}")
    return out


def comparison_problems(body: str | None, lead: str, unresolved: str | None,
                        reuse_first: str, unknown: tuple) -> list:
    """Check REUSE-FIRST items and the Comparison classes table, including the existing user source.

    Check the partial status line in the lead and, when all classes are present, the class counts
    in the lead and Unresolved list.
    """
    out = reuse_first_problems(reuse_first)
    if body is None:
        return out
    labels = {c for cs in REUSE_FIRST_CLASSES.values() for c in cs}
    rows, problems = table_rows(body, "comparison classes", CLASS_HEADING, CLASS_ROW, labels)
    out += problems
    got = {label: status for label, (status, _) in rows}
    if any(status != "compared" for status in got.values()) and STATUS_PARTIAL not in lead.splitlines():
        out.append(f"the lead does not state on its own line: {STATUS_PARTIAL}")
    public, private = unknown
    if public + private:
        existing_user = "existing user implementation"
        if got.get(existing_user) == "compared":
            out.append("existing user implementation is compared while the screening left repositories unknown")
        stated = f"{public} public and {private} private repositories stay unknown at screening"
        if any(stated not in source for label, (_, source) in rows if label == existing_user):
            out.append(f"the existing user implementation row does not state: {stated}")
    if len(got) == len(labels):
        out += class_sentence_problems(lead, unresolved, got)
    return out


def snapshot_page_problems(body: str | None, snaps: dict) -> list:
    """Check snapshot shape and compare counts against totals in Incumbent acceptance targets."""
    out = []
    totals = snapshot_totals(body) if body is not None else {}
    if body is not None and not totals:
        out.append("the Incumbent acceptance targets section does not state: one issue total for each incumbent snapshot")
    for stem, lines in snaps.items():
        out += [f"{stem}: {p}" for p in snapshot_shape_problems(lines, totals.get(stem), SNAPSHOT_BLANKS.get(stem))]
    return out


def doc_problems(text: str, recs: dict, modules: set, snaps: dict, reuse_first: str) -> list:
    """Check the page's audited sections, lead and counts against the published evidence."""
    lines = text.splitlines()
    lead = "\n".join(lines[:next_section(lines, 0)])
    bodies, out = {}, []
    for heading in (DECISIONS_SECTION, INCUMBENTS_SECTION, COVERAGE_SECTION,
                    CANDIDATES_SECTION, CLASSES_SECTION, UNRESOLVED_SECTION):
        bodies[heading], problems = section(lines, heading)
        out += problems
    decisions, incumbents, coverage = (bodies[h] for h in (DECISIONS_SECTION, INCUMBENTS_SECTION, COVERAGE_SECTION))
    if decisions is not None:
        out += decision_problems(decisions, recs)
    if incumbents is not None:
        out += cluster_row_problems(incumbents, recs)
    if coverage is not None:
        out += coverage_problems(coverage, recs, modules)
    counts, unknown = count_problems(text, bodies[CANDIDATES_SECTION], recs)
    out += counts
    out += comparison_problems(bodies[CLASSES_SECTION], lead, bodies[UNRESOLVED_SECTION], reuse_first, unknown)
    out += snapshot_page_problems(incumbents, snaps)
    hit = NEVER_PUBLISH.search(text)
    if hit:
        out.append(f"never-publish value of length {len(hit.group(0))} in the page")
    return out


def duplicate_first_cluster(rec: dict) -> None:
    """Plant: replace the second cluster with a copy of the first and trim rows to the cited count."""
    clusters = rec["benchmark_receipts"]
    clusters[1] = copy.deepcopy(clusters[0])
    cited = sum(len(numbers_of(c)) for c in clusters_of(rec))
    del rec["files_and_lines"][cited:]


def replaced(text: str, *pairs: tuple) -> str:
    """Plant: apply each (old, new) replacement once; old must be present."""
    for old, new in pairs:
        if old not in text:
            raise AssertionError(f"plant target missing: {old!r}")
        text = text.replace(old, new, 1)
    return text


class ReceiptTests(unittest.TestCase):
    """The published receipts, their issue snapshots and the summary page."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the template, module ids, receipts, snapshots, test logs, page and REUSE-FIRST once."""
        cls.template = load_json(TEMPLATE)
        cls.modules = {m["id"] for m in load_json(MODULES)}
        cls.recs = receipts()
        cls.snaps = {stem: read_snapshot(stem) for stem in INCUMBENTS.values()}
        cls.logs = run_logs()
        cls.text = DOC.read_text(encoding="utf-8")
        cls.reuse_first = REUSE_FIRST.read_text(encoding="utf-8")

    def problems(self, rec: dict, stem: str = "plurano__cistula", logs: dict | None = None) -> list:
        """Check one receipt, and an incumbent receipt against its snapshot too."""
        out = receipt_problems(rec, stem, self.template, self.modules, self.logs if logs is None else logs)
        return out + (snapshot_problems(rec, self.snaps[stem]) if stem in self.snaps else [])

    def page(self, text: str, recs: dict | None = None, snaps: dict | None = None,
             reuse_first: str | None = None) -> list:
        """Check page text against the receipts, snapshots and REUSE-FIRST (the published ones by default)."""
        return doc_problems(text, self.recs if recs is None else recs, self.modules,
                            self.snaps if snaps is None else snaps,
                            self.reuse_first if reuse_first is None else reuse_first)

    def page_line(self, prefix: str) -> str:
        """Return the published page line starting with a plant's prefix."""
        lines = self.text.splitlines()
        return next(lines[i] for i in range(len(lines)) if lines[i].startswith(prefix))

    def moved_to_page_end(self, fragment: str) -> str:
        """Remove a fragment from its published location and append it as a new paragraph."""
        return replaced(self.text, (fragment, "")) + "\n" + fragment.rstrip() + "\n"

    def test_every_receipt_passes(self) -> None:
        """Every published receipt has no problems."""
        for stem, rec in self.recs.items():
            with self.subTest(receipt=stem):
                self.assertEqual(self.problems(rec, stem), [])

    def test_published_set_is_exact(self) -> None:
        """The published receipts are exactly the expected files; a removed one is reported."""
        self.assertEqual(set_problems(self.recs), [])
        fewer = {k: v for k, v in self.recs.items() if k != "vidiko__alveus"}
        self.assertNotEqual(set_problems(fewer), [])
        self.assertNotEqual(set_problems({**self.recs, "plurano__other": {}}), [])

    def test_page_matches_receipts(self) -> None:
        """The published page passes the receipt, snapshot, screening count and REUSE-FIRST checks."""
        self.assertEqual(self.page(self.text), [])

    def test_page_lists_every_incumbent_cluster(self) -> None:
        """The Incumbent acceptance targets table has one row per receipt cluster."""
        expected = expected_clusters(self.recs)
        body, problems = section(self.text.splitlines(), INCUMBENTS_SECTION)
        self.assertEqual(problems, [])
        rows, problems = table_rows(body, "incumbent cluster", CLUSTER_HEADING, CLUSTER_ROW, set(dict(expected)))
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), len(expected))
        self.assertGreater(len(expected), 0)

    def test_decision_row_moved_to_page_end(self) -> None:
        """A repository row at the page end is missing from Decisions."""
        row = self.page_line("| `plurano/cistula` |")
        self.assertEqual(self.page(self.moved_to_page_end(row + "\n")),
                         ["decision table: missing label 'plurano/cistula'"])

    def test_pipeless_decision_row_in_table(self) -> None:
        """A row without its leading pipe inside Decisions is malformed."""
        row = self.page_line("| `lusoris/rhizomorph` |")
        text = replaced(self.text, (row, row + "\nother | x | M01 | reuse | MIT | why |"))
        self.assertEqual(self.page(text), ["decision table: malformed row for 'other'"])

    def test_cluster_row_moved_to_page_end(self) -> None:
        """A cluster row at the page end is missing from Incumbent acceptance targets."""
        row = self.page_line("| Courseplay | `service_handoff_and_autostart` |")
        self.assertEqual(self.page(self.moved_to_page_end(row + "\n")),
                         ["incumbent cluster table: missing label ('Courseplay', 'service_handoff_and_autostart')"])

    def test_pipeless_cluster_row_in_table(self) -> None:
        """A row without its leading pipe inside Incumbent acceptance targets is malformed."""
        row = self.page_line("| Courseplay | `service_handoff_and_autostart` |")
        text = replaced(self.text, (row, row + "\nother | x | 1 | 0 | 1 | y |"))
        self.assertEqual(self.page(text), ["incumbent cluster table: malformed row for ('other', 'x')"])

    def test_pipeless_coverage_row_in_table(self) -> None:
        """A line without its leading pipe after M18 is still inside the Module coverage table."""
        row = self.page_line("| M18 lab |")
        text = replaced(self.text, (row, row + "\nM01 other | `a/b` |"))
        self.assertEqual(self.page(text), ["module coverage table: malformed row for 'M01'"])

    def test_partial_status_moved_to_page_end(self) -> None:
        """A partial status line at the page end does not supply the lead's status."""
        self.assertEqual(self.page(self.moved_to_page_end(STATUS_PARTIAL + "\n\n")),
                         ["the lead does not state on its own line: Status: partial, not yet the reuse gate."])

    def test_held_back_prose_moved_to_page_end(self) -> None:
        """The held-back counts belong in the How candidates were found section."""
        stated = "three cover public repositories and four cover\nprivate ones"
        self.assertEqual(self.page(self.moved_to_page_end(stated)), [
            "the How candidates were found section does not state: three cover public repositories and four cover "
            "private ones",
        ])

    def test_short_answer_class_counts_moved_to_page_end(self) -> None:
        """The short-answer class counts belong in the lead."""
        stated = "None of the\nseven comparison classes in REUSE-FIRST is fully compared; two are partial"
        self.assertEqual(self.page(self.moved_to_page_end(stated)), [
            "the lead does not state: None of the seven comparison classes in REUSE-FIRST is fully compared; "
            "two are partial",
        ])

    def test_unresolved_class_counts_moved_to_page_end(self) -> None:
        """A separate paragraph at the end of Unresolved does not supply the list's class counts."""
        stated = "Five comparison classes are not compared and two are partial"
        text = self.moved_to_page_end(stated)
        expected = ["the Unresolved list does not state: Five comparison classes are not compared and two are partial"]
        self.assertEqual(self.page(text), expected)
        before, _, after = text.rpartition("\n\n")
        self.assertEqual(self.page(before + "\n \n" + after), expected)

    def test_snapshot_totals_moved_to_page_end(self) -> None:
        """The snapshot totals belong in Incumbent acceptance targets."""
        stated = "The\nsnapshots hold all 143 and 167 issues fetched on 2026-11-30"
        self.assertEqual(self.page(self.moved_to_page_end(stated)), [
            "the Incumbent acceptance targets section does not state: one issue total for each incumbent snapshot",
        ])

    def test_duplicate_module_coverage_section(self) -> None:
        """Two Module coverage sections yield one heading-count finding."""
        text = self.text + "\n## Module coverage\n\n| M01 other | `a/b` |\n"
        self.assertEqual(self.page(text), ["expected one section heading '## Module coverage', found 2"])

    def test_duplicate_comparison_classes_section(self) -> None:
        """Two Comparison classes sections yield one heading-count finding."""
        text = self.text + "\n## Comparison classes\n\n| other | compared | x |\n"
        self.assertEqual(self.page(text), ["expected one section heading '## Comparison classes', found 2"])

    def test_receipt_tables_read_through_the_last_nonblank_line(self) -> None:
        """Each receipt table reads a line without its leading pipe immediately before the blank."""
        plants = (
            ("| `Courseplay/Courseplay_FS25` |", "other | x | M01 | reuse | MIT | why |",
             "decision table: malformed row for 'other'"),
            ("| Courseplay | `service_handoff_and_autostart` |", "other | x | 1 | 0 | 1 | y |",
             "incumbent cluster table: malformed row for ('other', 'x')"),
            ("| M18 lab |", "M01 other | `a/b` |", "module coverage table: malformed row for 'M01'"),
        )
        for prefix, extra, expected in plants:
            with self.subTest(row=extra):
                last = self.page_line(prefix)
                text = replaced(self.text, (last + "\n\n", f"{last}\n{extra}\n\n"))
                self.assertEqual(self.page(text), [expected])

    def test_decision_table_moved_into_licence_decisions(self) -> None:
        """The repository decision table is missing when it only appears under Licence decisions."""
        table = DECISION_HEADING + self.text.partition(DECISION_HEADING)[2].partition("\n\n")[0]
        licence_start = "## Licence decisions\n\n"
        text = replaced(self.text, (table + "\n\n", ""), (licence_start, licence_start + table + "\n\n"))
        self.assertEqual(self.page(text), [f"decision table: expected one heading {DECISION_HEADING!r}, found 0"])

    def test_partial_status_joined_to_lead_paragraph(self) -> None:
        """The partial status must occupy a whole line, even when it stays in the lead."""
        text = replaced(self.text, (STATUS_PARTIAL + "\n\n", STATUS_PARTIAL + " "))
        self.assertEqual(self.page(text),
                         ["the lead does not state on its own line: Status: partial, not yet the reuse gate."])

    def test_missing_audited_section(self) -> None:
        """Removing an audited heading gives one heading-count finding for that section."""
        text = replaced(self.text, (UNRESOLVED_SECTION, "## Follow-up"))
        self.assertEqual(self.page(text), ["expected one section heading '## Unresolved', found 0"])

    def test_receipt_tables_require_complete_rows(self) -> None:
        """Malformed rows retain their repository, cluster pair or module id for diagnostics."""
        plants = (
            ("| `plurano/cistula` |", "decision table: malformed row for 'plurano/cistula'"),
            ("| Courseplay | `service_handoff_and_autostart` |",
             "incumbent cluster table: malformed row for ('Courseplay', 'service_handoff_and_autostart')"),
            ("| M18 lab |", "module coverage table: malformed row for 'M18'"),
        )
        for prefix, expected in plants:
            row = self.page_line(prefix)
            before_last_cell = row.removesuffix(" |").rsplit(" | ", 1)[0]
            for malformed in (before_last_cell + " |", row + " extra |"):
                with self.subTest(row=malformed):
                    self.assertEqual(self.page(replaced(self.text, (row, malformed))), [expected])
        row = self.page_line("| M18 lab |")
        self.assertEqual(self.page(replaced(self.text, (row, row.replace("M18 lab", "M18\tlab")))),
                         ["module coverage table: malformed row for 'M18'"])

    def test_receipt_table_heading_and_delimiter_are_required(self) -> None:
        """A missing table heading or wrong-width delimiter is reported in each receipt table."""
        for name, heading, width in (("decision", DECISION_HEADING, 6),
                                     ("incumbent cluster", CLUSTER_HEADING, 6),
                                     ("module coverage", COVERAGE_HEADING, 2)):
            with self.subTest(table=name):
                self.assertEqual(self.page(replaced(self.text, (heading + "\n", ""))),
                                 [f"{name} table: expected one heading {heading!r}, found 0"])
                lines = self.text.splitlines()
                delimiter = lines[lines.index(heading) + 1]
                text = replaced(self.text, (f"{heading}\n{delimiter}", f"{heading}\n| :--- |"))
                self.assertEqual(self.page(text),
                                 [f"{name} table: expected a {width}-cell delimiter row immediately after the heading"])

    def test_coverage_row_removed(self) -> None:
        """Removing M18 from the Module coverage table leaves the expected module label missing."""
        row = self.page_line("| M18 lab |")
        self.assertEqual(self.page(replaced(self.text, (row + "\n", ""))),
                         ["module coverage table: missing label 'M18'"])

    def test_receipt_tables_check_duplicate_and_unreceipted_labels(self) -> None:
        """Repeated receipt labels and well-shaped rows without receipts are reported in each table."""
        plants = (
            ("| `plurano/cistula` |", ("`plurano/cistula`", "`a/b`"),
             "decision table: repeated label 'plurano/cistula'", "decision table: unexpected label 'a/b'"),
            ("| Courseplay | `service_handoff_and_autostart` |", ("`service_handoff_and_autostart`", "`other`"),
             "incumbent cluster table: repeated label ('Courseplay', 'service_handoff_and_autostart')",
             "incumbent cluster table: unexpected label ('Courseplay', 'other')"),
            ("| M18 lab |", ("M18", "M01"),
             "module coverage table: repeated label 'M18'", "module coverage table: unexpected label 'M01'"),
        )
        for prefix, change, repeated, unexpected in plants:
            row = self.page_line(prefix)
            for added, expected in ((row, repeated), (replaced(row, change), unexpected)):
                with self.subTest(row=added):
                    self.assertEqual(self.page(replaced(self.text, (row, f"{row}\n{added}"))), [expected])

    def test_planted_receipt_defects_fail(self) -> None:
        """Each planted receipt defect is reported, field types and private values included."""
        base = self.recs["plurano__cistula"]
        plants = {
            "missing key": lambda r: r.pop("risks"),
            "extra key": lambda r: r.update(note="x"),
            "schema": lambda r: r.update(schema="handoff-v2"),
            "decision": lambda r: r.update(decision="maybe"),
            "short commit": lambda r: r.update(commit=r["commit"][:39]),
            "upper-case commit": lambda r: r.update(commit=r["commit"].upper()),
            "unknown module": lambda r: r.update(module_ids=["M99"]),
            "module id not a string": lambda r: r.update(module_ids=[{"id": "M18"}]),
            "adapt without module": lambda r: r.update(decision="adapt", module_ids=[]),
            "reuse without a passed test": lambda r: r.update(decision="reuse"),
            "empty reviewer": lambda r: r.update(reviewer=" "),
            "candidate id": lambda r: r.update(candidate_id="P00-plurano-other"),
            "repo": lambda r: r.update(repo="plurano/other"),
            "evidence rows null": lambda r: r.update(files_and_lines=None),
            "evidence row without a line": lambda r: r["files_and_lines"].__setitem__(0, "README.md"),
            "risks a string": lambda r: r.update(risks="none"),
            "api contract a number": lambda r: r.update(api_contract=5),
            "benchmark entry a string": lambda r: r["benchmark_receipts"].append("x"),
            "account id": lambda r: r["risks"].append("owner " + joined("7656119", "0" * 10)),
            "email": lambda r: r["risks"].append("mail " + joined("someone", "@", "example.org")),
        }
        homes = (joined("/ho", "me/someone/x"), joined("~", "/private/file"), joined("$", "HOME/private/file"),
                 joined("${", "HOME}/x"), joined("/ro", "ot/.ssh"), joined("c:", "\\users\\someone"),
                 joined("C:", "\\Users\\someone"), joined("%USER", "PROFILE%\\x"),
                 joined("C:", "/Users/someone/private"), joined("c:", "/users/someone"), joined("/Us", "ers/someone"))
        plants.update({f"home path {h}": (lambda r, h=h: r["risks"].append(f"see {h}")) for h in homes})
        for name, plant in plants.items():
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertNotEqual(self.problems(rec), [])

    def test_planted_reuse_claims_fail(self) -> None:
        """A reuse claim fails unless the command ran and passed and its committed log has the recorded sha256."""
        log, sha = "runs/cistula-pytest.log", hashlib.sha256(b"12 passed\n").hexdigest()
        ran = f"python -m pytest (Makefile:227): passed (12 tests), log {log} sha256:{sha}"
        claims = {
            "not run, then passed": "python -m pytest (Makefile:227): not run (read-only audit): passed",
            "passed without a log": "python -m pytest (Makefile:227): passed (12 tests)",
            "not run inside a well-formed claim": ran.replace("python -m pytest", "python -m pytest, not run,"),
            "log not committed": ran.replace(log, "runs/other.log"),
            "log sha256 differs": ran.replace(sha, "0" * 64),
            "no tests": ran.replace("(12 tests)", "(0 tests)"),
            "no source line": ran.replace(" (Makefile:227)", ""),
        }
        for name, claim in claims.items():
            with self.subTest(claim=name):
                rec = copy.deepcopy(self.recs["plurano__cistula"])
                rec.update(decision="reuse", test_commands_and_results=[claim])
                self.assertNotEqual(self.problems(rec, logs={log: sha}), [])

    def test_planted_cluster_defects_fail(self) -> None:
        """Each planted incumbent cluster defect is reported, snapshot rows included."""
        stem = "incumbent-autodrive"
        base = self.recs[stem]
        self.assertEqual(base["benchmark_receipts"][0]["open_count"], 1)
        rows = set(base["files_and_lines"])
        uncited = next(f"issues.tsv:{n}" for n in range(2, len(self.snaps[stem]) + 1)
                       if self.snaps[stem][n - 1] and f"issues.tsv:{n}" not in rows)
        plants = {
            "count": lambda r: r["benchmark_receipts"][0].update(count=99),
            "open above count": lambda r: r["benchmark_receipts"][0].update(open_count=99),
            "negative open": lambda r: r["benchmark_receipts"][0].update(open_count=-1),
            "open count true": lambda r: r["benchmark_receipts"][0].update(open_count=True),
            "issue number true": lambda r: r["benchmark_receipts"][0]["issue_numbers"].__setitem__(0, True),
            "open count off by one": lambda r: r["benchmark_receipts"][0].update(open_count=2),
            "repeated issue": lambda r: r["benchmark_receipts"][0]["issue_numbers"].append(
                r["benchmark_receipts"][0]["issue_numbers"][0]),
            "row dropped": lambda r: r["files_and_lines"].pop(),
            "row not a snapshot line": lambda r: r["files_and_lines"].__setitem__(0, "README.md:1"),
            "repeated row": lambda r: r["files_and_lines"].__setitem__(1, r["files_and_lines"][0]),
            "row of an uncited issue": lambda r: r["files_and_lines"].__setitem__(0, uncited),
            "row past the snapshot": lambda r: r["files_and_lines"].__setitem__(0, "issues.tsv:9999"),
            "duplicate cluster": duplicate_first_cluster,
        }
        for name, plant in plants.items():
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertNotEqual(self.problems(rec, stem), [])

    def test_planted_snapshot_defects_fail(self) -> None:
        """A changed header or a never-publish value in the snapshot is reported."""
        stem = "incumbent-courseplay"
        rec, lines = self.recs[stem], self.snaps[stem]
        self.assertEqual(snapshot_problems(rec, lines), [])
        self.assertNotEqual(snapshot_problems(rec, ["number\tstate"] + lines[1:]), [])
        planted = "1\topen\t0\t2026-01-01 " + joined("/ho", "me/someone")
        self.assertNotEqual(snapshot_problems(rec, lines + [planted]), [])
        flipped = [line.replace("\tclosed\t", "\topen\t") for line in lines]
        self.assertNotEqual(snapshot_problems(rec, flipped), [], "states drive the open counts")

    def test_planted_snapshot_shape_defects_fail(self) -> None:
        """Check the exact findings for uncited row defects, extra blanks and a changed page total."""
        stem = "incumbent-autodrive"
        lines = self.snaps[stem]
        cited = {int(row.split(":")[1]) for row in self.recs[stem]["files_and_lines"]}
        self.assertNotIn(len(lines), cited, "the last row is uncited, so removing it moves no cited row")
        first = next(n for n in range(len(lines) - 1, 1, -1)
                     if {n, n + 1}.isdisjoint(cited) and lines[n - 1] and lines[n])
        number = lines[first - 1].split("\t")[0]
        swapped = list(lines)
        swapped[first - 1], swapped[first] = lines[first], lines[first - 1]
        plants = {
            "row removed": (lines[:-1], ["the snapshot holds 142 issues, Incumbent acceptance targets states 143"]),
            "row added": (lines + ["9999\topen\t0\t2026-11-30"],
                          ["the snapshot holds 144 issues, Incumbent acceptance targets states 143"]),
            "malformed row": (
                lines[:first - 1] + [f"{number}\topen\tmany\t2026-10-13"] + lines[first:],
                [f"snapshot line {first} is not number, state, comments, created",
                 "the snapshot holds 142 issues, Incumbent acceptance targets states 143"],
            ),
            "repeated issue": (lines[:first] + [f"{number}\topen\t0\t2026-10-16"] + lines[first + 1:],
                               ["the snapshot names an issue twice"]),
            "rows out of order": (swapped, ["the snapshot is not sorted by comment count, then issue number"]),
            "blank line added": (lines + [""], ["blank snapshot lines (68, 146) are not the documented (68,)"]),
        }
        for name, (planted, expected) in plants.items():
            with self.subTest(plant=name):
                self.assertEqual(self.page(self.text, snaps={**self.snaps, stem: planted}),
                                 [f"{stem}: {problem}" for problem in expected])
        self.assertEqual(self.page(replaced(self.text, ("all 143 and 167", "all 144 and 167"))),
                         ["incumbent-autodrive: the snapshot holds 143 issues, Incumbent acceptance targets states 144"])

    def test_boundaries_pass(self) -> None:
        """Values at the edge of each rule pass."""
        rec = copy.deepcopy(self.recs["vidiko__alveus"])
        self.assertEqual(rec["module_ids"], [])
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "unknown may name no module")
        rec["commit"] = "0" * 40
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "40 hex digits is the exact length")
        rec["risks"].append("version 1.25.1.0, https://example.org/home, https://example.org/root/x, "
                            + joined("docs/root/x, http://users/list and a~", "/b"))
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "versions and URL paths are not home paths")
        elsewhere = joined("/export", "/users/someone/project")
        self.assertIsNone(NEVER_PUBLISH.search(elsewhere), "the page states this limit: other home folders pass")
        log, sha = "runs/cistula-pytest.log", hashlib.sha256(b"12 passed\n").hexdigest()
        cistula = copy.deepcopy(self.recs["plurano__cistula"])
        cistula["decision"] = "reuse"
        cistula["test_commands_and_results"] = [
            f"python -m pytest (Makefile:227): passed (12 tests), log {log} sha256:{sha}"]
        self.assertEqual(self.problems(cistula, logs={log: sha}), [], "reuse with a logged passing run passes")

    def test_planted_decision_and_cluster_rows_fail(self) -> None:
        """Each planted decision-table or cluster-row defect on the page is reported."""
        commit = self.recs["plurano__cistula"]["commit"]
        row = f"| `plurano/cistula` | `{commit}` | M18 | unknown | EUPL-1.2 |"
        cluster = "| AutoDrive | `parking_and_service` | 7 | 5 |"
        other = next(line for line in self.text.splitlines() if line.startswith("| AutoDrive | `steering"))
        late = commit[:39] + ("1" if commit[39] == "0" else "0")
        plants = {
            "decision changed": replaced(self.text, (row, row.replace("| unknown |", "| adapt |"))),
            "commit changed after its twelfth digit": replaced(self.text, (row, row.replace(commit, late))),
            "commit shortened to twelve digits": replaced(self.text, (row, row.replace(commit, commit[:12]))),
            "licence changed": replaced(self.text, (row, row.replace("| EUPL-1.2 |", "| MIT |"))),
            "row removed": replaced(self.text, (row, "| removed |")),
            "count changed": replaced(self.text, (cluster, cluster.replace("| 7 | 5 |", "| 7 | 4 |"))),
            "cluster row duplicated": replaced(self.text, (other, next(
                line for line in self.text.splitlines() if line.startswith(cluster)))),
            "account id": self.text + "\nowner " + joined("7656119", "0" * 10) + "\n",
            "home path": self.text + "\nsee " + joined("~", "/notes") + "\n",
        }
        for name, text in plants.items():
            with self.subTest(plant=name):
                self.assertNotEqual(self.page(text), [])
        found = self.page(plants["count changed"])
        self.assertEqual(found, ["incumbent cluster row differs from receipt: AutoDrive parking_and_service"])
        recs = copy.deepcopy(self.recs)
        recs["plurano__cistula"]["commit"] = late
        self.assertNotEqual(self.page(self.text, recs), [], "a receipt commit changed after its twelfth digit")

    def test_duplicate_cluster_in_receipt_and_page_fails(self) -> None:
        """A cluster duplicated in both the receipt and the page, replacing another, is reported."""
        recs = copy.deepcopy(self.recs)
        first, second = recs["incumbent-autodrive"]["benchmark_receipts"][:2]
        lines = self.text.splitlines()
        first_row = next(line for line in lines if f"| `{first['cluster']}` |" in line)
        second_row = next(line for line in lines if f"| `{second['cluster']}` |" in line)
        duplicate_first_cluster(recs["incumbent-autodrive"])
        text = self.text.replace(second_row, first_row)
        self.assertNotEqual(self.page(text, recs), [])
        self.assertNotEqual(self.problems(recs["incumbent-autodrive"], "incumbent-autodrive"), [])

    def test_audited_tables_check_every_row(self) -> None:
        """The three audited tables reject extra labels, short rows and missing headings."""
        tables = (
            ("organisation", ORG_HEADING, "other", "| other | 1 | 0 |", "| other | 1 |",
             ("| Total | 51 | 46 |", "{extra}\n| Total | 51 | 46 |"), "| Total | 51 | 46 |"),
            ("held-back", HELD_HEADING, "internal", "| internal | 0 | 0 | 0 |", "| internal | 0 | 0 |",
             ("| public | 2 | 0 | 1 |", "| public | 2 | 0 | 1 |\n{extra}"), "| private | 3 | 1 | 0 |"),
            ("screening verdict", VERDICT_HEADING, "maybe", "| maybe (planted) | 0 | 0 |", "| maybe (planted) | 0 |",
             ("| 10 | 4 |", "| 10 | 4 |\n{extra}"),
             "| unknown (overlap not decidable from the screening inputs) | 2 | 11 |"),
        )
        for name, heading, label, extra, short, (anchor, insert), last in tables:
            with self.subTest(table=name, plant="extra label"):
                self.assertEqual(self.page(replaced(self.text, (anchor, insert.format(extra=extra)))),
                                 [f"{name} table: unexpected label {label!r}"])
            with self.subTest(table=name, plant="extra label at end"):
                text = replaced(self.text, (f"{last}\n\n", f"{last}\n{extra}\n\n"))
                self.assertEqual(self.page(text), [f"{name} table: unexpected label {label!r}"])
            with self.subTest(table=name, plant="short row"):
                self.assertEqual(self.page(replaced(self.text, (anchor, insert.format(extra=short)))),
                                 [f"{name} table: malformed row for {short.split('|', 2)[1].strip()!r}"])
            with self.subTest(table=name, plant="missing heading"):
                self.assertEqual(self.page(replaced(self.text, (f"{heading}\n", ""))),
                                 [f"{name} table: expected one heading {heading!r}, found 0"])

    def test_published_decision_and_class_tables_check_every_row(self) -> None:
        """Check extra decision and class rows, including a bare decision and an invalid class status."""
        decision_end = "| `reject` | 0 |\n\n"
        class_start = "| installed mods |"
        plants = (
            (decision_end, "| `reject` | 0 |\n| other | 0 |\n\n", ["published decision table: malformed row for 'other'"]),
            (decision_end, "| `reject` | 0 |\n| `other` | 0 |\n\n", ["published decision table: unexpected label 'other'"]),
            (class_start, f"| other | partial | source |\n{class_start}", ["comparison classes table: unexpected label 'other'"]),
            (class_start, f"| installed mods | pending | source |\n{class_start}", [
                "comparison classes table: malformed row for 'installed mods'",
                "comparison classes table: repeated label 'installed mods'",
            ]),
            (f"{COUNT_HEADING}\n", "", [f"published decision table: expected one heading {COUNT_HEADING!r}, found 0"]),
            (f"{CLASS_HEADING}\n", "", [f"comparison classes table: expected one heading {CLASS_HEADING!r}, found 0"]),
        )
        for old, new, expected in plants:
            with self.subTest(plant=new, anchor=old):
                self.assertEqual(self.page(replaced(self.text, (old, new))), expected)

    def test_table_heading_must_be_unique_in_its_scope(self) -> None:
        """Count both organisation headings across the page and class headings within their section."""
        org_end = "| Total | 51 | 46 |\n\n"
        leads = "## Leads not yet receipted\n\n"
        duplicate = f"{ORG_HEADING}\n| :--- | ---: | ---: |\n| lusoris | 99 | 26 |\n\n"
        for anchor in (org_end, leads):
            with self.subTest(anchor=anchor):
                self.assertEqual(self.page(replaced(self.text, (anchor, anchor + duplicate))),
                                 [f"organisation table: expected one heading {ORG_HEADING!r}, found 2"])
        class_table = f"{CLASS_HEADING}\n| :--- | :--- | :--- |\n| installed mods | compared | source |\n\n"
        self.assertEqual(self.page(replaced(self.text, (leads, leads + class_table))), [])
        self.assertEqual(self.page(replaced(self.text, (leads, class_table + leads))),
                         [f"comparison classes table: expected one heading {CLASS_HEADING!r}, found 2"])

    def test_table_block_ends_at_first_blank_line(self) -> None:
        """Report malformed lines within the table, and accept a paragraph after a blank line."""
        org_end = "| Total | 51 | 46 |\n"
        middle = "| lusoris | 21 | 26 |\n"
        plants = ((org_end, "other | 1 | 0 |", "other"), (middle, "other | 1 | 0 |", "other"),
                  (org_end, "other", "other"), (org_end, "> other", "> other"))
        for anchor, line, label in plants:
            with self.subTest(anchor=anchor, row=line):
                text = replaced(self.text, (anchor, f"{anchor}{line}\n"))
                self.assertEqual(self.page(text), [f"organisation table: malformed row for {label!r}"])
        self.assertEqual(self.page(replaced(self.text, (org_end, org_end + "\nA separate paragraph.\n"))), [])

    def test_table_delimiter_is_required_after_heading(self) -> None:
        """Require a three-cell organisation delimiter immediately after the heading and only there."""
        delimiter = "| :--- | ---: | ---: |\n"
        first_row = "| lusoris | 21 | 26 |\n"
        start = f"{ORG_HEADING}\n{delimiter}{first_row}"
        missing_delimiter = "organisation table: expected a 3-cell delimiter row immediately after the heading"
        plants = (
            ("missing", first_row, missing_delimiter),
            ("short", f"| --- |\n{first_row}", missing_delimiter),
            ("long", f"| --- | --- | --- | --- |\n{first_row}", missing_delimiter),
            ("displaced", first_row + delimiter, missing_delimiter),
            ("repeated", delimiter * 2 + first_row, "organisation table: malformed row for ':---'"),
        )
        for name, body_start, expected in plants:
            with self.subTest(plant=name):
                text = replaced(self.text, (start, f"{ORG_HEADING}\n{body_start}"))
                self.assertEqual(self.page(text), [expected])
        optional_pipes = f"{ORG_HEADING}\n:- | -: | -:\n{first_row}"
        self.assertEqual(self.page(replaced(self.text, (start, optional_pipes))), [])

    def test_count_table_checks_each_repeated_row(self) -> None:
        """Compare counts on both occurrences of a repeated verdict, even when both differ."""
        reject = "| reject (no module overlap, fork or archived) | 39 | 31 |"
        wrong = f"{reject.replace('39', '38')}\n{reject.replace('31', '30')}"
        repeated = "screening verdict table: repeated label 'reject'"
        self.assertEqual(self.page(replaced(self.text, (reject, wrong))), [
            repeated,
            "screening verdict table: 'reject' counts (38, 31) differ from (39, 31)",
            "screening verdict table: 'reject' counts (39, 30) differ from (39, 31)",
        ])
        self.assertEqual(self.page(replaced(self.text, (reject, f"{reject}\n{reject}"))), [repeated])

    def test_table_reads_labels_from_malformed_rows(self) -> None:
        """Report a malformed row without marking its label missing, including a verdict with an explanation."""
        plants = (
            ("| lusoris | 21 | 26 |", "organisation table: malformed row for 'lusoris'"),
            ("| deep (read in full or noted as a lead) | 10 | 4 |",
             "screening verdict table: malformed row for 'deep (read in full or noted as a lead)'"),
        )
        for row, expected in plants:
            with self.subTest(row=row):
                self.assertEqual(self.page(replaced(self.text, (row, row.removesuffix(" |")))), [expected])

    def test_unknown_counts_belong_to_existing_user_source(self) -> None:
        """Require unknown counts in the existing user implementation source, regardless of other occurrences."""
        stated = "2 public and 11 private repositories stay unknown at screening"
        mods = "| installed mods | not compared | "
        leads = "## Leads not yet receipted"
        without = replaced(self.text, (f"; {stated} |", " |"))
        for anchor, new in ((mods, f"{mods}{stated}; "), (leads, f"{stated}.\n\n{leads}")):
            with self.subTest(destination=anchor):
                self.assertEqual(self.page(replaced(without, (anchor, new))),
                                 [f"the existing user implementation row does not state: {stated}"])
                self.assertEqual(self.page(replaced(self.text, (anchor, new))), [])

    def test_planted_count_and_coverage_defects_fail(self) -> None:
        """Check exact page findings for each edit and the findings from removing a published receipt."""
        lusoris_count = ("| lusoris | 21 | 26 |", "| lusoris | 22 | 26 |")
        lusoris_finding = "organisation table: 'lusoris' counts (22, 26) differ from (21, 26)"
        plants = (
            ("held-back count", ["held-back table: 'public' counts (2, 0, 2) differ from (2, 0, 1)"],
             ("| public | 2 | 0 | 1 |", "| public | 2 | 0 | 2 |")),
            ("held-back counts redistributed", ["held-back table: 'public' counts (1, 1, 1) differ from (2, 0, 1)"],
             ("| public | 2 | 0 | 1 |", "| public | 1 | 1 | 1 |")),
            ("held-back heading changed", [f"held-back table: expected one heading {HELD_HEADING!r}, found 0"],
             (HELD_HEADING, "| Visibility | external_reference | reject | unknown |")),
            ("held-back prose", ["the How candidates were found section does not state: three cover public "
                                 "repositories and four cover private ones"],
             ("three cover public", "two cover public")),
            ("organisation count", [lusoris_finding], lusoris_count),
            ("organisation counts redistributed",
             [lusoris_finding, "organisation table: 'plurano' counts (10, 7) differ from (11, 7)"],
             lusoris_count, ("| plurano | 11 | 7 |", "| plurano | 10 | 7 |")),
            ("verdict count", ["screening verdict table: 'reject' counts (38, 31) differ from (39, 31)"],
             ("| 39 | 31 |", "| 38 | 31 |")),
            ("verdict label repeated", ["screening verdict table: repeated label 'reject'",
                                        "screening verdict table: missing label 'deep'",
                                        "screening verdict table: 'reject' counts (10, 4) differ from (39, 31)"],
             ("| deep (read", "| reject (read")),
            ("decision count", ["published decision table: 'unknown' counts (3,) differ from (2,)"],
             ("| `unknown` | 2 |", "| `unknown` | 3 |")),
            ("coverage row", ["module coverage row differs: M18"],
             ("| M18 lab | `plurano/cistula`", "| M18 lab | `plurano/amussis`")),
            ("uncovered list", ["uncovered module list is not: M01, M02, M03, M04, M05, M06, M11, M12, M13, M14, M15, M16, M17"],
             (": M01, M02,", ": M02,")),
            ("comparison class removed", ["comparison classes table: unexpected label 'installed modules'",
                                          "comparison classes table: missing label 'installed mods'"],
             ("| installed mods |", "| installed modules |")),
            ("partial status removed", ["the lead does not state on its own line: Status: partial, not yet the reuse gate."],
             (STATUS_PARTIAL, "Status: complete.")),
            ("class counts in the short answer", [
                "the lead does not state: None of the seven comparison classes in REUSE-FIRST is fully compared; two are partial",
            ], ("two are partial", "one is partial")),
            ("class counts in Unresolved",
             ["the Unresolved list does not state: Five comparison classes are not compared and two are partial"],
             ("not compared and two", "not compared and one")),
            ("unknown repositories in the class row", [
                "the existing user implementation row does not state: 2 public and 11 private repositories stay unknown at screening",
            ], ("2 public and 11 private repositories stay", "2 public and 10 private repositories stay")),
            ("fleet screening compared", [
                "existing user implementation is compared while the screening left repositories unknown",
                "the lead does not state: One of the seven comparison classes in REUSE-FIRST is fully compared; one is partial",
                "the Unresolved list does not state: Five comparison classes are not compared and one is partial",
            ], ("| existing user implementation | partial |", "| existing user implementation | compared |")),
        )
        for name, expected, *pairs in plants:
            with self.subTest(plant=name):
                self.assertEqual(self.page(replaced(self.text, *pairs)), expected)
        fewer = {k: v for k, v in self.recs.items() if k != "vidiko__alveus"}
        text = "\n".join(line for line in self.text.splitlines() if "`vidiko/alveus`" not in line)
        self.assertEqual(self.page(text, fewer) + set_problems(fewer), [
            "held-back counts do not add up to 14 minus 6 published",
            "published decision table: 'unknown' counts (2,) differ from (1,)",
            "published receipts differ from the expected set: missing ['vidiko__alveus'], extra []",
        ])

    def test_planted_reuse_first_changes_fail(self) -> None:
        """A comparison item added to, renamed in or dropped from REUSE-FIRST.md is reported."""
        self.assertEqual(reuse_first_problems(self.reuse_first), [])
        plants = {
            "item added": ("established external references;", "established external references; vendor samples;"),
            "item renamed": ("native documented functionality;", "native functionality;"),
            "item dropped": ("native documented functionality; ", ""),
        }
        for name, pair in plants.items():
            with self.subTest(plant=name):
                self.assertNotEqual(self.page(self.text, reuse_first=replaced(self.reuse_first, pair)), [])

    def test_duplicate_json_key_is_refused(self) -> None:
        """A JSON object with a repeated key is refused."""
        with self.assertRaises(ValueError):
            json.loads('{"decision": "reuse", "decision": "reject"}', object_pairs_hook=unique_object)


if __name__ == "__main__":
    unittest.main()

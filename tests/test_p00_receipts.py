# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for the P00 reuse receipts and their summary page.

Checks every JSON file under docs/p00/receipts against the receipt template,
the module registry and the published issue snapshots under docs/p00/issues,
and checks that docs/p00/reuse-audit.md equals docs/p00/reuse-audit.md.tmpl
rendered byte for byte. The renderer is string.Template. It fills one named
slot per compared value from the receipts, the snapshots, the audited screening
breakdown and the comparison class statuses; every other byte is template text.
Planted defects show that each check fails when it should. Planted private
values are assembled at run time, so no line of this file holds one whole.
The module imports only the standard library.
"""

from __future__ import annotations

import collections
import copy
import hashlib
import io
import json
import pathlib
import re
import string
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECEIPTS = ROOT / "docs" / "p00" / "receipts"
SNAPSHOTS = ROOT / "docs" / "p00" / "issues"
RUNS = ROOT / "docs" / "p00" / "runs"
DOC = ROOT / "docs" / "p00" / "reuse-audit.md"
DOC_TEMPLATE = ROOT / "docs" / "p00" / "reuse-audit.md.tmpl"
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
MAX_PAGE_BYTES = 100_000
# The anchor lint reads literals only. Build dollar signs needed at runtime.
DOLLAR = chr(0x24)
COMMIT = re.compile(r"[0-9a-f]{40}")
COUNT_DIGITS = 10
DIGITS = rf"[0-9]{{1,{COUNT_DIGITS}}}"
POSITIVE = rf"[1-9][0-9]{{0,{COUNT_DIGITS - 1}}}"
ISSUE_ROW = re.compile(rf"issues\.tsv:({POSITIVE})")
FILE_ROW = re.compile(r"[\w./@+-]+:[1-9][0-9]*(?:-[1-9][0-9]*)?")
SNAPSHOT_HEADER = "number\tstate\tcomments\tcreated"
SNAPSHOT_ROW = re.compile(rf"({POSITIVE})\t(open|closed)\t({DIGITS})\t([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})")
SNAPSHOT_BLANKS = {"incumbent-autodrive": (68,), "incumbent-courseplay": ()}
LICENCE = re.compile(r"([A-Za-z0-9.+-]+)(?s:.*)")
RAN_AND_PASSED = re.compile(
    r"(.+?) \(([\w./@+-]+:[1-9][0-9]*)\): passed \(([1-9][0-9]*) tests?\), "
    r"log (runs/[\w.-]+\.log) sha256:([0-9a-f]{64})"
)
NEVER_PUBLISH = re.compile(
    r"(?s:.*?)(7656119[0-9]{10}"
    r"|/home/[^\s/\"]+|/Users/[^\s/\"]+|(?<![A-Za-z0-9])(?i:[a-z]:[\\/]+users[\\/]+)"
    r"|(?i:%userprofile%)|(?i:steamuser)"
    r"|(?<![\w~/.-])~/|\$\{?HOME\b|(?<![\w.:/-])/root(?:/|\b)"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+" r")(?s:.*)"
)
# The audited breakdown behind the page's count tables, recounted on 2026-11-30: organisation
# counts from `gh repo list` per visibility, verdicts from the withheld screening file, held-back
# counts from the withheld receipts. A recount that changes them updates these and the page.
SCREENED_ORGS = {"lusoris": (21, 26), "plurano": (11, 7), "tekmora": (9, 11), "vidiko": (10, 2)}
SCREENING_VERDICTS = {"deep": (10, 4), "reject": (39, 31), "unknown": (2, 11)}
HELD_BACK = {"public": (2, 0, 1), "private": (3, 1, 0)}
HELD_COLUMNS = ("reject", "external_reference", "unknown")
# The status of each comparison class on the page, from the audit's reading of REUSE-FIRST.md.
# A change here must come with the evidence behind the new status.
CLASS_STATUS = {
    "existing user implementation": "partial",
    "native documented functionality": "not compared",
    "AutoDrive and Courseplay": "partial",
    "forks of AutoDrive and Courseplay": "not compared",
    "installed mods": "not compared",
    "established external references": "not compared",
    "clean new implementation": "not compared",
}
STATUSES = frozenset({"compared", "partial", "not compared"})
SPDX_BLOCK = "<!--\nSPDX-FileCopyrightText: 2026 Lusoris\nSPDX-License-Identifier: EUPL-1.2\n-->\n"
PAGE_SIZE_FINDING = f"reuse audit page exceeds {MAX_PAGE_BYTES} bytes"
TEMPLATE_SIZE_FINDING = f"reuse audit template exceeds {MAX_PAGE_BYTES} bytes"
PAGE_UTF8_FINDING = "reuse audit page is not valid UTF-8"
TEMPLATE_UTF8_FINDING = "reuse audit template is not valid UTF-8"
INVALID_FINDING = "reuse audit template has an invalid placeholder"
DIFFER_FINDING = "reuse audit page differs from its template at line {line}"
# Each "Compare alternatives" item of REUSE-FIRST.md and the page classes it stands for.
REUSE_FIRST_CLASSES = {
    "existing user implementation": ("existing user implementation",),
    "native documented functionality": ("native documented functionality",),
    "AD, CP, forks and installed mods": (
        "AutoDrive and Courseplay", "forks of AutoDrive and Courseplay", "installed mods"),
    "established external references": ("established external references",),
    "clean new implementation only for justified gaps": ("clean new implementation",),
}
COMPARE_LINE = re.compile(r"- Compare alternatives: ([^.]+)\..*")
WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen")
STATUS_PARTIAL = "Status: partial, not yet the reuse gate."
INCUMBENTS = {"AutoDrive": "incumbent-autodrive", "Courseplay": "incumbent-courseplay"}
# The slots of one Decisions row and of one cluster row, in column order, after the row key.
ROW_FIELDS = {"decision_": ("repo", "commit", "modules", "decision", "licence"),
              "cluster_": ("incumbent", "name", "count", "open", "issues")}


def joined(*parts: str) -> str:
    """Assemble a planted value at run time, so no line of this file holds it whole."""
    return "".join(parts)


def word(n: int) -> str:
    """Spell a small count as the page does; larger counts stay digits."""
    return WORDS[n] if 0 <= n < len(WORDS) else str(n)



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
    hit = LICENCE.fullmatch(field) if isinstance(field, str) else None
    return hit.group(1) if hit else ""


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
    hit = NEVER_PUBLISH.fullmatch("\n".join(lines))
    if hit:
        out.append(f"never-publish value of length {len(hit.group(1))} in the snapshot")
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


def snapshot_shape_problems(lines: list, total: int | None, blanks: tuple | None) -> list:
    """Check all snapshot rows for shape, unique issues, ordering and documented blank lines.

    Compare the issue count when the caller supplies the expected total.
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
        out.append(f"the snapshot holds {len(keys)} issues, expected {total}")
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
    hit = NEVER_PUBLISH.fullmatch(json.dumps(rec, ensure_ascii=False))
    if hit:
        out.append(f"never-publish value of length {len(hit.group(1))}")
    return out + identity_problems(rec, stem) + cluster_problems(rec)


def slot_name(*parts: str) -> str:
    """Map a data key to its template slot name, the same way every time.

    Each part is lower-cased, every character outside a-z and 0-9 becomes an underscore, and the parts
    are joined by one underscore. The first part names the kind of value and starts with a letter, so
    the result matches [a-z][a-z0-9_]*. Two keys can map to one name; collect_slots refuses that.
    """
    return "_".join(re.sub(r"[^a-z0-9]", "_", part.lower()) for part in parts)


def decision_slots(recs: dict) -> list:
    """Slots for the Decisions table: repository, commit, modules, decision and licence of each published
    receipt, in column order."""
    pairs = []
    # The receipt loader bounds recs by MAX_RECEIPTS.
    for rec in list(recs.values())[:MAX_RECEIPTS]:
        ids = rec.get("module_ids")
        modules = ", ".join(map(str, ids[:MAX_LIST])) if isinstance(ids, list) else ""
        cells = (("repo", rec.get("repo")), ("commit", rec.get("commit")), ("modules", modules or "none"),
                 ("decision", rec.get("decision")), ("licence", licence(rec)))
        # Five cells per receipt.
        pairs += [(("decision", str(rec.get("repo")), field), str(value)) for field, value in cells]
    return pairs


def count_slots(recs: dict) -> list:
    """Slots for the count of published receipts under each decision."""
    counts = collections.Counter(rec.get("decision") for rec in recs.values())
    # DECISIONS has five members.
    return [(("count", decision), str(counts[decision])) for decision in sorted(DECISIONS)]


def coverage_slots(recs: dict, modules: set) -> list:
    """Slots for Module coverage: the backticked fleet repository of each (module, repository) pair
    and the modules no fleet receipt names."""
    pairs, covered = [], set()
    # At most MAX_RECEIPTS receipts and MAX_LIST module ids per receipt.
    for stem, rec in recs.items():
        if stem.startswith("incumbent-") or not isinstance(rec.get("module_ids"), list):
            continue
        for module in map(str, rec["module_ids"][:MAX_LIST]):
            pairs.append((("coverage", module, str(rec.get("repo"))), f"`{rec.get('repo')}`"))
            covered.add(module)
    return pairs + [(("uncovered", "modules"), ", ".join(sorted(modules - covered)))]


def cluster_slots(recs: dict) -> list:
    """Slots for each incumbent cluster row, in column order: the incumbent label, the cluster name as the
    receipt spells it, its count, open count and issue numbers."""
    pairs = []
    # Two incumbents, each bounded by MAX_LIST clusters.
    for label, stem in INCUMBENTS.items():
        for c in clusters_of(recs.get(stem, {})):
            key = ("cluster", stem, str(c["cluster"]))
            numbers = ", ".join(map(str, numbers_of(c)[:MAX_LIST]))
            pairs += [(key + ("incumbent",), label), (key + ("name",), str(c["cluster"])),
                      (key + ("count",), str(c.get("count"))), (key + ("open",), str(c.get("open_count"))),
                      (key + ("issues",), numbers)]
    return pairs


def screening_slots() -> list:
    """Slots for the organisation, verdict and held-back tables, from the audited constants."""
    pairs = []
    # The audited tables have fixed labels and count tuples.
    for org, counts in SCREENED_ORGS.items():
        pairs += [(("org", org, side), str(n)) for side, n in zip(("public", "private"), counts)]
    for side, index in (("public", 0), ("private", 1)):
        pairs.append((("org", "total", side), str(sum(v[index] for v in SCREENED_ORGS.values()))))
    for verdict, counts in SCREENING_VERDICTS.items():
        pairs += [(("verdict", verdict, side), str(n)) for side, n in zip(("public", "private"), counts)]
    for visibility, counts in HELD_BACK.items():
        pairs += [(("held", visibility, column), str(n)) for column, n in zip(HELD_COLUMNS, counts)]
    return pairs


def sentence_slots(recs: dict) -> list:
    """Slots for the counting sentences of How candidates were found, spelled with word()."""
    held = TOTAL_RECEIPTS - len(recs)
    public, private = sum(HELD_BACK["public"]), sum(HELD_BACK["private"])
    return [
        (("sentence", "candidates"), word(TOTAL_RECEIPTS).capitalize()),
        (("sentence", "fleet"), word(TOTAL_RECEIPTS - len(INCUMBENTS))),
        (("sentence", "published"), word(len(recs)).capitalize()),
        (("sentence", "held", "back"), word(held)),
        (("sentence", "held", "public"), word(public)),
        (("sentence", "held", "private"), word(private)),
    ]


def class_slots() -> list:
    """Slots for each comparison class label and status, the class counts in Short answer and in Unresolved,
    and the unknown-repository counts in the Comparison classes paragraph and its first table row."""
    count = collections.Counter(CLASS_STATUS.values())
    done, part, none = count["compared"], count["partial"], count["not compared"]
    partial = f"{word(part)} {'is' if part == 1 else 'are'} partial"
    public, private = SCREENING_VERDICTS.get("unknown", (0, 0))
    pairs = [(("class", name), name) for name in CLASS_STATUS]
    pairs += [(("status", name), status) for name, status in CLASS_STATUS.items()]
    return pairs + [
        (("short", "compared"), "None" if done == 0 else word(done).capitalize()),
        (("short", "total"), word(len(CLASS_STATUS))),
        (("short", "verb"), "is" if done < 2 else "are"),
        (("short", "partial"), partial),
        (("unresolved", "none"), word(none).capitalize()),
        (("unresolved", "noun"), "class is" if none == 1 else "classes are"),
        (("unresolved", "partial"), partial),
        (("unknown", "paragraph", "public"), str(public)), (("unknown", "paragraph", "private"), str(private)),
        (("unknown", "row", "public"), str(public)), (("unknown", "row", "private"), str(private)),
    ]


def snapshot_slots(snaps: dict) -> list:
    """Slots for the issue total of each snapshot: the rows that have the four-field shape."""
    # Two snapshots, each bounded by MAX_SNAPSHOT_LINES.
    return [(("snapshot", "issues", stem),
             str(sum(1 for line in snaps.get(stem, [])[1:MAX_SNAPSHOT_LINES] if SNAPSHOT_ROW.fullmatch(line))))
            for stem in INCUMBENTS.values()]


def slot_pairs(recs: dict, modules: set, snaps: dict) -> list:
    """Return [(data key, text)] for every compared value on the page. Keys are tuples of strings;
    two keys can share a slot name."""
    return (decision_slots(recs) + count_slots(recs) + coverage_slots(recs, modules) + cluster_slots(recs)
            + screening_slots() + sentence_slots(recs) + class_slots() + snapshot_slots(snaps))


def collect_slots(pairs: list) -> tuple:
    """Return ({slot name: text}, findings). Two data keys with one slot name give a finding, and the
    first key keeps the name; nothing is overwritten."""
    slots, owners, out = {}, {}, []
    # The pair list is bounded by the receipts, snapshots and fixed tables.
    for key, text in pairs:
        name = slot_name(*key)
        if name in slots:
            out.append(f"slot name collision: {name} from {owners[name]!r} and {key!r}")
        else:
            slots[name], owners[name] = text, key
    return slots, out


def expected_slots(recs: dict, modules: set, snaps: dict) -> dict:
    """Return {slot name: text} for every compared value, or raise ValueError naming each slot name
    collision."""
    slots, problems = collect_slots(slot_pairs(recs, modules, snaps))
    if problems:
        raise ValueError("; ".join(problems))
    return slots


def slot_uses(template_text: str) -> list:
    """Return the name of every named or braced placeholder in order, repeats included."""
    found = (hit.group("named") or hit.group("braced") for hit in string.Template.pattern.finditer(template_text))
    return [name for name in found if name is not None]


def template_problems(template_text: str, slots: dict) -> list:
    """Problems with the template itself: an invalid placeholder, or slot names that differ from the
    data, or a slot written more than once, then row_slot_problems. An invalid placeholder is the only
    finding when present."""
    template = string.Template(template_text)
    if not template.is_valid():
        return [INVALID_FINDING]
    names = set(template.get_identifiers())
    out = [f"template slot without data: {name}" for name in sorted(names - set(slots))]
    out += [f"data without a template slot: {name}" for name in sorted(set(slots) - names)]
    uses = collections.Counter(slot_uses(template_text))
    out += [f"template slot used more than once: {name}" for name in sorted(uses) if uses[name] > 1]
    return out + row_slot_problems(template_text)


def _fielded_slots_in_place(slots: list, prefix: str, fields: tuple) -> bool:
    """True when the row holds no slot starting with prefix, or exactly one per field, in field order, all
    sharing one row key (`<key>_<field>`)."""
    mine = [name for name in slots if name.startswith(prefix)]
    if not mine:
        return True
    head = f"_{fields[0]}"
    key = mine[0][:-len(head)] if mine[0].endswith(head) else ""
    return bool(key) and mine == [f"{key}_{field}" for field in fields]


def _row_slots_in_place(line: str, slots: list) -> bool:
    """True when a table row's slots sit in place: ROW_FIELDS rows hold their fields in column order under one
    key, a class row's second slot is the status of the same class, and each coverage slot names the module
    that starts the row (the first word of the first cell, lower-cased)."""
    # ROW_FIELDS has two entries.
    if not all(_fielded_slots_in_place(slots, prefix, fields) for prefix, fields in ROW_FIELDS.items()):
        return False
    first = slots[0]
    if first.startswith("class_") and slots[1:2] != ["status_" + first[len("class_"):]]:
        return False
    cells = line.split("|", 2)
    words = cells[1].split() if len(cells) > 1 else []
    module = words[0].lower() if words else ""
    return all(name.startswith(f"coverage_{module}_") for name in slots if name.startswith("coverage_"))


def row_slot_problems(template_text: str) -> list:
    """One finding per table row (a line starting with `|`) whose slots are out of place, naming its
    one-based line and its slots in order. Lines outside tables are not checked; the slot names alone
    decide, so a row may still hold the right slots under the wrong header column."""
    out = []
    # The template is read up to MAX_PAGE_BYTES, which bounds its lines.
    for number, line in enumerate(template_text.splitlines(), start=1):
        slots = slot_uses(line) if line.startswith("|") else []
        if slots and not _row_slots_in_place(line, slots):
            out.append(f"template line {number}: slots out of place: {', '.join(slots)}")
    return out


def render_template(template_text: str, slots: dict) -> str:
    """Fill the template. A name without data raises KeyError and an invalid placeholder ValueError."""
    return string.Template(template_text).substitute(slots)


def decode_text(raw: bytes, finding: str) -> tuple:
    """Return (text, []) for strict UTF-8 bytes, or ("", [finding]) when they are not valid UTF-8."""
    try:
        return raw.decode("utf-8"), []
    except UnicodeDecodeError:
        return "", [finding]


def read_bounded(path: pathlib.Path) -> bytes:
    """Read at most MAX_PAGE_BYTES + 1 bytes, so a longer file shows as exactly one byte over the bound."""
    with path.open("rb") as handle:
        return handle.read(MAX_PAGE_BYTES + 1)


def first_difference(page: bytes, rendered: bytes) -> int:
    """Return the 1-based number of the first line, ended by LF only, where two byte strings differ.
    When one is a prefix of the other, return the first line past the shorter one."""
    page_lines, rendered_lines = io.BytesIO(page).readlines(), io.BytesIO(rendered).readlines()
    # Both inputs are bounded by MAX_PAGE_BYTES or the rendered template.
    for number, (a, b) in enumerate(zip(page_lines, rendered_lines), start=1):
        if a != b:
            return number
    return min(len(page_lines), len(rendered_lines)) + 1


def page_problems(page: bytes, template_text: str, slots: dict) -> list:
    """Check the page bytes against the template rendered from the slots, byte for byte.

    Stops at the first failing stage: a page over MAX_PAGE_BYTES, then a page that is not strict UTF-8,
    then template and slot problems, then the first differing line (the render runs only when the
    template and the slots agree). The never-publish scan runs on the decoded page text after every
    stage that reaches it. Callers hold the template to the same size and encoding bounds through
    file_problems, which reads bytes.
    """
    if len(page) > MAX_PAGE_BYTES:
        return [PAGE_SIZE_FINDING]
    text, out = decode_text(page, PAGE_UTF8_FINDING)
    if out:
        return out
    out = template_problems(template_text, slots)
    if not out:
        rendered = render_template(template_text, slots).encode("utf-8")
        if rendered != page:
            out.append(DIFFER_FINDING.format(line=first_difference(page, rendered)))
    hit = NEVER_PUBLISH.fullmatch(text)
    if hit:
        out.append(f"never-publish value of length {len(hit.group(1))} in the page")
    return out


def file_problems(page: bytes, template: bytes, slots: dict) -> list:
    """Check the page and template file bytes, each as read by read_bounded: the template size and
    UTF-8 findings come first and end the check, then page_problems."""
    if len(template) > MAX_PAGE_BYTES:
        return [TEMPLATE_SIZE_FINDING]
    text, out = decode_text(template, TEMPLATE_UTF8_FINDING)
    return out or page_problems(page, text, slots)


def class_status_problems(template_text: str) -> list:
    """CLASS_STATUS holds exactly the classes of REUSE_FIRST_CLASSES with known statuses. While any class is
    not compared the template holds STATUS_PARTIAL as a whole line, and once every class is compared it
    holds no such line; the sentence quoted inside another line (the Reproduce list) counts for neither.
    The existing user implementation is not compared while the screening left repositories unknown."""
    out = []
    classes = {c for cs in REUSE_FIRST_CLASSES.values() for c in cs}
    if set(CLASS_STATUS) != classes:
        out.append(f"CLASS_STATUS classes differ from REUSE_FIRST_CLASSES: missing "
                   f"{sorted(classes - set(CLASS_STATUS))}, extra {sorted(set(CLASS_STATUS) - classes)}")
    # CLASS_STATUS is a fixed table of seven classes.
    out += [f"class {name!r} has the unknown status {status!r}"
            for name, status in CLASS_STATUS.items() if status not in STATUSES]
    stated = STATUS_PARTIAL in template_text.splitlines()
    every = all(status == "compared" for status in CLASS_STATUS.values())
    if not every and not stated:
        out.append(f"the template does not state: {STATUS_PARTIAL}")
    if every and stated:
        out.append(f"the template states {STATUS_PARTIAL} while every class is compared")
    if sum(SCREENING_VERDICTS.get("unknown", (0, 0))) and CLASS_STATUS.get("existing user implementation") == "compared":
        out.append("existing user implementation is compared while the screening left repositories unknown")
    return out


def constant_problems(recs: dict, template_text: str) -> list:
    """Consistency of the audited constants: verdict sums equal the organisation totals, held-back counts
    add up to TOTAL_RECEIPTS minus the published receipts, then the class_status_problems checks."""
    out = []
    total = tuple(sum(v[i] for v in SCREENED_ORGS.values()) for i in (0, 1))
    if tuple(sum(v[i] for v in SCREENING_VERDICTS.values()) for i in (0, 1)) != total:
        out.append("screening verdicts do not add up to the organisation totals")
    if sum(map(sum, HELD_BACK.values())) != TOTAL_RECEIPTS - len(recs):
        out.append(f"held-back counts do not add up to {TOTAL_RECEIPTS} minus {len(recs)} published")
    return out + class_status_problems(template_text)


def reuse_first_problems(reuse_first: str) -> list:
    """The Compare alternatives items are exactly the keys of REUSE_FIRST_CLASSES."""
    # The file check bounds this scan and the length of the split item list.
    if len(reuse_first) > MAX_PAGE_BYTES:
        return [f"REUSE-FIRST text exceeds {MAX_PAGE_BYTES} characters"]
    matches = [hit.group(1) for line in reuse_first.splitlines() if (hit := COMPARE_LINE.fullmatch(line))]
    items = matches[0].split("; ") if len(matches) == 1 else []
    if len(items) != len(set(items)) or set(items) != set(REUSE_FIRST_CLASSES):
        return [f"REUSE-FIRST comparison items {items} differ from REUSE_FIRST_CLASSES; update it and the page"]
    return []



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
        """Load the receipt template, module ids, receipts, snapshots, test logs, page, page template, slots
        and REUSE-FIRST once."""
        cls.template = load_json(TEMPLATE)
        cls.modules = {m["id"] for m in load_json(MODULES)}
        cls.recs = receipts()
        cls.snaps = {stem: read_snapshot(stem) for stem in INCUMBENTS.values()}
        cls.logs = run_logs()
        cls.page_raw = read_bounded(DOC)
        cls.template_raw = read_bounded(DOC_TEMPLATE)
        cls.template_text = cls.template_raw.decode("utf-8")
        cls.slots = expected_slots(cls.recs, cls.modules, cls.snaps)
        cls.reuse_first = REUSE_FIRST.read_text(encoding="utf-8")

    def problems(self, rec: dict, stem: str = "plurano__cistula", logs: dict | None = None) -> list:
        """Check one receipt, and an incumbent receipt against its snapshot too."""
        out = receipt_problems(rec, stem, self.template, self.modules, self.logs if logs is None else logs)
        return out + (snapshot_problems(rec, self.snaps[stem]) if stem in self.snaps else [])


    def test_every_receipt_passes(self) -> None:
        """Every published receipt has no problems."""
        for stem, rec in self.recs.items():
            with self.subTest(receipt=stem):
                self.assertEqual(self.problems(rec, stem), [])

    def test_published_set_is_exact(self) -> None:
        """The published receipts are exactly the expected files; a removed one is reported."""
        self.assertEqual(set_problems(self.recs), [])
        fewer = {k: v for k, v in self.recs.items() if k != "vidiko__alveus"}
        self.assertEqual(set_problems(fewer), [
            "published receipts differ from the expected set: missing ['vidiko__alveus'], extra []",
        ])
        self.assertEqual(set_problems({**self.recs, "plurano__other": {}}), [
            "published receipts differ from the expected set: missing [], extra ['plurano__other']",
        ])


    def test_planted_receipt_defects_fail(self) -> None:
        """Check exact findings for malformed receipt fields and incomplete reuse claims."""
        base = self.recs["plurano__cistula"]
        plants = (
            ("missing key", lambda r: r.pop("risks"), ['missing key: risks']),
            ("extra key", lambda r: r.update(note="x"), ['extra key: note']),
            ("schema", lambda r: r.update(schema="handoff-v2"), ["schema 'handoff-v2' is not handoff-v1"]),
            ("decision", lambda r: r.update(decision="maybe"),
             ["decision 'maybe' not in ['adapt', 'external_reference', 'reject', 'reuse', 'unknown']"]),
            ("short commit", lambda r: r.update(commit=r["commit"][:39]),
             [f"commit '{base['commit'][:39]}' is not 40 lowercase hex digits"]),
            ("upper-case commit", lambda r: r.update(commit=r["commit"].upper()),
             [f"commit '{base['commit'].upper()}' is not 40 lowercase hex digits"]),
            ("unknown module", lambda r: r.update(module_ids=["M99"]),
             ["module_ids ['M99'] not all in modules.json"]),
            ("module id not a string", lambda r: r.update(module_ids=[{"id": "M18"}]),
             ['module_ids must be a list of at most 1000 str items', "module_ids [{'id': 'M18'}] not all in modules.json"]),
            ("adapt without module", lambda r: r.update(decision="adapt", module_ids=[]),
             ['decision adapt names no module']),
            ("reuse without a passed test", lambda r: r.update(decision="reuse"),
             ["decision reuse needs a test command that ran and passed, with its log under runs/ and its sha256"]),
            ("empty reviewer", lambda r: r.update(reviewer=" "), ['reviewer is empty']),
            ("candidate id", lambda r: r.update(candidate_id="P00-plurano-other"),
             ["candidate_id 'P00-plurano-other' does not match file plurano__cistula"]),
            ("repo", lambda r: r.update(repo="plurano/other"),
             ["repo 'plurano/other' does not match file plurano__cistula"]),
            ("evidence rows null", lambda r: r.update(files_and_lines=None),
             ['files_and_lines must be a list of at most 1000 str items']),
            ("evidence row without a line", lambda r: r["files_and_lines"].__setitem__(0, "README.md"),
             ['files_and_lines rows must be <path>:<line> or <path>:<first>-<last>']),
            ("risks a string", lambda r: r.update(risks="none"),
             ['risks must be a list of at most 1000 str items']),
            ("api contract a number", lambda r: r.update(api_contract=5),
             ['api_contract must be a string or null']),
            ("benchmark entry a string", lambda r: r["benchmark_receipts"].append("x"),
             ['benchmark_receipts must be a list of at most 1000 dict items']),
        )
        # Each fixed fixture targets one receipt field.
        for name, plant, expected in plants:
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertEqual(self.problems(rec), expected)

    def test_planted_private_receipt_values_fail(self) -> None:
        """Each synthetic private value yields the exact matched length in the receipt."""
        values = (
            (joined("7656119", "0" * 10), 17), (joined("someone", "@", "example.org"), 19),
            (joined("/ho", "me/someone/x"), 13), (joined("~", "/private/file"), 2),
            (joined(DOLLAR, "HOME/private/file"), 5), (joined("${", "HOME}/x"), 6),
            (joined("/ro", "ot/.ssh"), 6), (joined("c:", "\\users\\someone"), 11),
            (joined("C:", "\\Users\\someone"), 11), (joined("%USER", "PROFILE%\\x"), 13),
            (joined("C:", "/Users/someone/private"), 9), (joined("c:", "/users/someone"), 9),
            (joined("/Us", "ers/someone"), 14),
        )
        # Thirteen fixed private-value formats.
        for value, length in values:
            with self.subTest(value=value):
                rec = copy.deepcopy(self.recs["plurano__cistula"])
                rec["risks"].append(f"see {value}")
                self.assertEqual(self.problems(rec), [f"never-publish value of length {length}"])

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
        # Seven fixed unsupported reuse claims.
        for name, claim in claims.items():
            with self.subTest(claim=name):
                rec = copy.deepcopy(self.recs["plurano__cistula"])
                rec.update(decision="reuse", test_commands_and_results=[claim])
                self.assertEqual(self.problems(rec, logs={log: sha}), [
                    "decision reuse needs a test command that ran and passed, with its log under runs/ and its sha256",
                ])

    def test_planted_cluster_defects_fail(self) -> None:
        """Each planted incumbent cluster defect is reported, snapshot rows included."""
        stem = "incumbent-autodrive"
        base = self.recs[stem]
        self.assertEqual(base["benchmark_receipts"][0]["open_count"], 1)
        rows = set(base["files_and_lines"])
        uncited = next(f"issues.tsv:{n}" for n in range(2, len(self.snaps[stem]) + 1)
                       if self.snaps[stem][n - 1] and f"issues.tsv:{n}" not in rows)
        cluster = "cluster steering_oscillation_and_road_departure"
        missing_one = "snapshot rows name 0 uncited issues and miss 1 cited ones"
        plants = (
            ("count", lambda r: r["benchmark_receipts"][0].update(count=99),
             [f"{cluster}: count 99 != 7 distinct issues"]),
            ("open above count", lambda r: r["benchmark_receipts"][0].update(open_count=99),
             [f"{cluster}: open_count 99 is not an integer in 0..7", f"{cluster}: open_count 99 != 1 open in the snapshot"]),
            ("negative open", lambda r: r["benchmark_receipts"][0].update(open_count=-1),
             [f"{cluster}: open_count -1 is not an integer in 0..7", f"{cluster}: open_count -1 != 1 open in the snapshot"]),
            ("open count true", lambda r: r["benchmark_receipts"][0].update(open_count=True),
             [f"{cluster}: open_count True is not an integer in 0..7"]),
            ("issue number true", lambda r: r["benchmark_receipts"][0]["issue_numbers"].__setitem__(0, True),
             [f"{cluster}: issue_numbers must be positive integers", 'snapshot rows name 1 uncited issues and miss 0 cited ones']),
            ("open count off by one", lambda r: r["benchmark_receipts"][0].update(open_count=2),
             [f"{cluster}: open_count 2 != 1 open in the snapshot"]),
            ("repeated issue", lambda r: r["benchmark_receipts"][0]["issue_numbers"].append(
                r["benchmark_receipts"][0]["issue_numbers"][0]),
             [f"{cluster}: count 7 != 7 distinct issues",
              "files_and_lines must be 91 issues.tsv:<line> rows, one per cited issue"]),
            ("row dropped", lambda r: r["files_and_lines"].pop(),
             ['files_and_lines must be 90 issues.tsv:<line> rows, one per cited issue', missing_one]),
            ("row not a snapshot line", lambda r: r["files_and_lines"].__setitem__(0, "README.md:1"),
             ["files_and_lines must be 90 issues.tsv:<line> rows, one per cited issue",
              "row 'README.md:1' is not an issue line of the snapshot", missing_one]),
            ("repeated row", lambda r: r["files_and_lines"].__setitem__(1, r["files_and_lines"][0]),
             ['files_and_lines repeats a row', 'two rows name issue 526', missing_one]),
            ("row of an uncited issue", lambda r: r["files_and_lines"].__setitem__(0, uncited),
             ['snapshot rows name 1 uncited issues and miss 1 cited ones']),
            ("row past the snapshot", lambda r: r["files_and_lines"].__setitem__(0, "issues.tsv:9999"),
             ["row 'issues.tsv:9999' is not an issue line of the snapshot", missing_one]),
            ("duplicate cluster", duplicate_first_cluster,
             ['a cluster name appears twice', 'snapshot rows name 8 uncited issues and miss 1 cited ones']),
        )
        # Thirteen fixed defects across the first cluster and its evidence rows.
        for name, plant, expected in plants:
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertEqual(self.problems(rec, stem), expected)

    def test_planted_snapshot_defects_fail(self) -> None:
        """Check exact snapshot findings for a changed header, a private value and changed issue states."""
        stem = "incumbent-courseplay"
        rec, lines = self.recs[stem], self.snaps[stem]
        self.assertEqual(snapshot_problems(rec, lines), [])
        self.assertEqual(snapshot_problems(rec, ["number\tstate"] + lines[1:]),
                         ["snapshot line 1 is not the header number, state, comments, created"])
        planted = "1\topen\t0\t2026-01-01 " + joined("/ho", "me/someone")
        self.assertEqual(snapshot_problems(rec, lines + [planted]),
                         ["never-publish value of length 13 in the snapshot"])
        flipped = [line.replace("\tclosed\t", "\topen\t") for line in lines]
        counts = (
            ("freezes_and_frame_drops", 2, 9), ("savegame_and_session_load", 0, 8),
            ("field_detection", 4, 8), ("course_generation_geometry", 6, 9),
            ("harvester_unloader_coordination", 7, 10), ("turns_and_boundary_adherence", 5, 9),
            ("bales_and_wrapping", 4, 7), ("silo_and_loader_work", 3, 7),
            ("implement_specific_handling", 8, 11), ("mod_conflicts_and_lua_errors", 5, 11),
            ("speed_and_settings", 4, 5), ("service_handoff_and_autostart", 6, 7),
        )
        # The twelve published Courseplay clusters all have closed issues.
        self.assertEqual(snapshot_problems(rec, flipped), [
            f"cluster {name}: open_count {opened} != {count} open in the snapshot"
            for name, opened, count in counts
        ])
    def test_planted_snapshot_shape_defects_fail(self) -> None:
        """Check the exact findings for uncited row defects, extra blanks and a changed expected total."""
        stem = "incumbent-autodrive"
        lines = self.snaps[stem]
        blanks, total = SNAPSHOT_BLANKS[stem], int(self.slots["snapshot_issues_incumbent_autodrive"])
        self.assertEqual(snapshot_shape_problems(lines, total, blanks), [])
        cited = {int(row.split(":")[1]) for row in self.recs[stem]["files_and_lines"]}
        self.assertNotIn(len(lines), cited, "the last row is uncited, so removing it moves no cited row")
        first = next(n for n in range(len(lines) - 1, 1, -1)
                     if {n, n + 1}.isdisjoint(cited) and lines[n - 1] and lines[n])
        number = lines[first - 1].split("\t")[0]
        swapped = list(lines)
        swapped[first - 1], swapped[first] = lines[first], lines[first - 1]
        plants = {
            "row removed": (lines[:-1], [f"the snapshot holds {total - 1} issues, expected {total}"]),
            "row added": (lines + ["9999\topen\t0\t2026-11-30"],
                          [f"the snapshot holds {total + 1} issues, expected {total}"]),
            "malformed row": (
                lines[:first - 1] + [f"{number}\topen\tmany\t2026-10-13"] + lines[first:],
                [f"snapshot line {first} is not number, state, comments, created",
                 f"the snapshot holds {total - 1} issues, expected {total}"],
            ),
            "repeated issue": (lines[:first] + [f"{number}\topen\t0\t2026-10-16"] + lines[first + 1:],
                               ["the snapshot names an issue twice"]),
            "rows out of order": (swapped, ["the snapshot is not sorted by comment count, then issue number"]),
            "blank line added": (lines + [""],
                                 [f"blank snapshot lines (68, {len(lines) + 1}) are not the documented (68,)"]),
        }
        for name, (planted, expected) in plants.items():
            with self.subTest(plant=name):
                self.assertEqual(snapshot_shape_problems(planted, total, blanks), expected)
        self.assertEqual(snapshot_shape_problems(lines, total + 1, blanks),
                         [f"the snapshot holds {total} issues, expected {total + 1}"])
        self.assertEqual(snapshot_shape_problems(lines, None, blanks), [], "no expected total, no count check")

    def test_snapshot_numeric_fields_are_bounded(self) -> None:
        """A numeric snapshot field of COUNT_DIGITS digits passes; one digit more, or 4301 digits, is a
        line-specific finding and never a ValueError from int()."""
        bad = "snapshot line 2 is not number, state, comments, created"
        ten, eleven, huge = "9" * COUNT_DIGITS, "9" * (COUNT_DIGITS + 1), "9" * 4301
        rows = {
            "comment count at the bound": (f"5\topen\t{ten}\t2026-01-01", []),
            "comment count past the bound": (f"5\topen\t{eleven}\t2026-01-01", [bad]),
            "comment count of 4301 digits": (f"5\topen\t{huge}\t2026-01-01", [bad]),
            "issue number at the bound": (f"{ten}\topen\t0\t2026-01-01", []),
            "issue number past the bound": (f"{eleven}\topen\t0\t2026-01-01", [bad]),
            "issue number of 4301 digits": (f"{huge}\topen\t0\t2026-01-01", [bad]),
        }
        for name, (row, expected) in rows.items():
            with self.subTest(row=name):
                self.assertEqual(snapshot_shape_problems([SNAPSHOT_HEADER, row], None, ()), expected)
        stem = "incumbent-autodrive"
        rec, lines = self.recs[stem], list(self.snaps[stem])
        n = int(rec["files_and_lines"][0].split(":")[1])
        lines[n - 1] = f"5\topen\t{huge}\t2026-01-01"
        states, problems = snapshot_states(rec, lines)
        self.assertEqual(problems, [f"row 'issues.tsv:{n}' is not an issue line of the snapshot"])
        self.assertNotIn(5, states)

    def test_boundaries_pass(self) -> None:
        """Check allowed edge cases for modules, commit length, private values and reuse logs."""
        rec = copy.deepcopy(self.recs["vidiko__alveus"])
        self.assertEqual(rec["module_ids"], [])
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "unknown may name no module")
        rec["commit"] = "0" * 40
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "40 hex digits is the exact length")
        rec["risks"].append("version 1.25.1.0, https://example.org/home, https://example.org/root/x, "
                            + joined("docs/root/x, http://users/list and a~", "/b"))
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "versions and URL paths are not home paths")
        elsewhere = joined("/export", "/users/someone/project")
        self.assertIsNone(NEVER_PUBLISH.fullmatch(elsewhere), "this /export example falls outside the checked patterns")
        log, sha = "runs/cistula-pytest.log", hashlib.sha256(b"12 passed\n").hexdigest()
        cistula = copy.deepcopy(self.recs["plurano__cistula"])
        cistula["decision"] = "reuse"
        cistula["test_commands_and_results"] = [
            f"python -m pytest (Makefile:227): passed (12 tests), log {log} sha256:{sha}"]
        self.assertEqual(self.problems(cistula, logs={log: sha}), [], "reuse with a logged passing run passes")

    def test_planted_reuse_first_changes_fail(self) -> None:
        """A comparison item added to, renamed in or dropped from REUSE-FIRST.md is reported."""
        self.assertEqual(reuse_first_problems(self.reuse_first), [])
        baseline = list(REUSE_FIRST_CLASSES)
        plants = (
            (("established external references;", "established external references; vendor samples;"),
             [*baseline[:4], "vendor samples", baseline[4]]),
            (("native documented functionality;", "native functionality;"),
             [baseline[0], "native functionality", *baseline[2:]]),
            (("clean new implementation only for justified gaps", ""), [*baseline[:4], ""]),
        )
        # Three fixed modifications to the comparison list.
        for pair, items in plants:
            with self.subTest(plant=pair):
                self.assertEqual(reuse_first_problems(replaced(self.reuse_first, pair)), [
                    f"REUSE-FIRST comparison items {items} differ from REUSE_FIRST_CLASSES; update it and the page",
                ])

    def check(self, page: bytes | None = None, template: bytes | None = None, slots: dict | None = None) -> list:
        """Run file_problems on the published bytes and slots, with any one of them replaced by a plant."""
        return file_problems(self.page_raw if page is None else page,
                             self.template_raw if template is None else template,
                             self.slots if slots is None else slots)

    def slots_for(self, recs: dict | None = None, snaps: dict | None = None) -> dict:
        """Return the slots for the published data, with receipts or snapshots replaced by a plant."""
        return expected_slots(self.recs if recs is None else recs, self.modules,
                              self.snaps if snaps is None else snaps)

    def test_published_page_equals_its_template(self) -> None:
        """The published page, template, receipts, snapshots and constants have no problems; the page equals
        its rendered template and both start with the SPDX block once CRLF line ends are read as LF."""
        self.assertEqual(self.check(), [])
        self.assertEqual(constant_problems(self.recs, self.template_text), [])
        for stem, lines in self.snaps.items():
            with self.subTest(snapshot=stem):
                total = int(self.slots[f"snapshot_issues_{stem.replace('-', '_')}"])
                self.assertEqual(snapshot_shape_problems(lines, total, SNAPSHOT_BLANKS[stem]), [])
        rendered = render_template(self.template_text, self.slots).encode("utf-8").replace(b"\r\n", b"\n")
        spdx = SPDX_BLOCK.encode("utf-8")
        page, template = self.page_raw.replace(b"\r\n", b"\n"), self.template_raw.replace(b"\r\n", b"\n")
        # The checkout bytes, then a CRLF copy of both files as a Windows checkout may hold them.
        for label, raw_page, raw_template in (("checkout", self.page_raw, self.template_raw),
                                              ("CRLF", page.replace(b"\n", b"\r\n"), template.replace(b"\n", b"\r\n"))):
            with self.subTest(line_endings=label):
                self.assertEqual(raw_page.replace(b"\r\n", b"\n"), rendered)
                self.assertTrue(raw_page.replace(b"\r\n", b"\n").startswith(spdx))
                self.assertTrue(raw_template.replace(b"\r\n", b"\n").startswith(spdx))
        self.assertLessEqual(len(self.page_raw), MAX_PAGE_BYTES)

    def test_slot_names_are_valid_and_deterministic(self) -> None:
        """Every slot name matches [a-z][a-z0-9_]*, the mapping is fixed, and each slot is used once."""
        for name in self.slots:
            with self.subTest(slot=name):
                self.assertRegex(name, re.compile(r"[a-z][a-z0-9_]*\Z"))
        self.assertEqual(slot_name("decision", "Stephan-S/FS25_AutoDrive", "commit"),
                         "decision_stephan_s_fs25_autodrive_commit")
        self.assertEqual(slot_name("cluster", "x", "a.b c", "open"), "cluster_x_a_b_c_open")
        self.assertEqual(slot_uses(self.template_text).count("count_reuse"), 1)
        self.assertEqual(sorted(slot_uses(self.template_text)), sorted(self.slots))

    def test_planted_page_defects_fail(self) -> None:
        """Each page defect gives one finding at the line where it was planted, computed from the plant."""
        page = self.page_raw

        def line_at(raw: bytes, index: int) -> int:
            """Return the 1-based line of a byte index."""
            return raw.count(b"\n", 0, index) + 1

        def edited(marker: bytes, new: bytes) -> tuple:
            """Return (planted page, line of the marker) after replacing the marker once."""
            index = page.index(marker)
            return page[:index] + new + page[index + len(marker):], line_at(page, index)

        cell, cell_line = edited(b"EUPL-1.2 | Standard-library", b"EUPL-1.3 | Standard-library")
        prose, prose_line = edited(b"Before fae writes", b"before fae writes")
        spdx, spdx_line = edited(b"Lusoris", b"Lusoriz")
        blank_at = page.index(b"# P00")
        half = page[:len(page) // 2]
        crlf = page.replace(b"\n", b"\r\n")
        plants = {
            "table cell": (cell, cell_line), "prose": (prose, prose_line), "SPDX block": (spdx, spdx_line),
            "CRLF": (crlf, line_at(crlf, crlf.index(b"\r"))),
            "extra trailing newline": (page + b"\n", page.count(b"\n") + 1),
            "last newline removed": (page[:-1], page.count(b"\n")),
            "blank line after the SPDX block": (page[:blank_at] + b"\n" + page[blank_at:], line_at(page, blank_at)),
            "appended line": (page + b"appended\n", page.count(b"\n") + 1),
            "cut at half length": (half, half.count(b"\n") + 1),
        }
        for name, (planted, line) in plants.items():
            with self.subTest(plant=name):
                self.assertNotEqual(planted, page)
                self.assertEqual(self.check(page=planted), [DIFFER_FINDING.format(line=line)])
        self.assertEqual(spdx_line, 2)
        self.assertGreater(prose_line, 5)

    def test_planted_data_defects_fail(self) -> None:
        """A changed receipt, cluster, snapshot, screening constant or class status makes the page differ
        at the first affected line, and the consistency checks that apply fail too."""
        page = self.page_raw

        def line_of(marker: bytes) -> int:
            """Return the 1-based line holding the first copy of a marker in the published page."""
            return page.count(b"\n", 0, page.index(marker)) + 1

        def planted(key: str, change) -> dict:
            """Return slots after applying a change to a copy of one receipt."""
            recs = copy.deepcopy(self.recs)
            change(recs[key])
            return self.slots_for(recs)

        row = line_of(b"| `plurano/cistula` |")
        first_cluster = line_of(b"| `steering_oscillation_and_road_departure` |")
        cistula, clusters, autodrive = "plurano__cistula", "benchmark_receipts", "incumbent-autodrive"
        longer = self.snaps[autodrive] + ["9999\topen\t0\t2026-11-30"]
        plants = {
            "receipt commit": (planted(cistula, lambda r: r.update(commit="0" * 40)), row),
            "receipt decision": (planted(cistula, lambda r: r.update(decision="reject")), row),
            "receipt licence": (planted(cistula, lambda r: r.update(
                license_and_provenance=r["license_and_provenance"].replace("EUPL-1.2", "MIT", 1))), row),
            "receipt module order": (planted("tekmora__epitrop", lambda r: r.update(module_ids=["M10", "M08"])),
                                     line_of(b"| `tekmora/epitrop` |")),
            "cluster count": (planted(autodrive, lambda r: r[clusters][0].update(count=99)), first_cluster),
            "cluster open count": (planted(autodrive, lambda r: r[clusters][0].update(open_count=9)), first_cluster),
            "cluster issue number": (planted(autodrive, lambda r: r[clusters][0]["issue_numbers"].__setitem__(0, 1)),
                                     first_cluster),
            "snapshot row added": (self.slots_for(snaps={**self.snaps, autodrive: longer}),
                                   line_of(b"snapshots hold all")),
        }
        for name, (slots, line) in plants.items():
            with self.subTest(plant=name):
                self.assertNotEqual(slots, self.slots)
                self.assertEqual(self.check(slots=slots), [DIFFER_FINDING.format(line=line)])
        swapped = planted(cistula, lambda r: r.update(module_ids=["M17"]))
        self.assertEqual(self.check(slots=swapped), [
            "template slot without data: coverage_m18_plurano_cistula",
            "data without a template slot: coverage_m17_plurano_cistula"], "another module changes the slot set")
        sums = "screening verdicts do not add up to the organisation totals"
        constants = (
            (SCREENED_ORGS, {"lusoris": (22, 26)}, b"| lusoris | 21", sums),
            (SCREENING_VERDICTS, {"deep": (11, 4)}, b"| deep (", sums),
            (HELD_BACK, {"private": (3, 1, 1)}, b"counted below, without names",
             f"held-back counts do not add up to {TOTAL_RECEIPTS} minus {len(self.recs)} published"),
        )
        for table, change, marker, message in constants:
            with self.subTest(constant=marker):
                with mock.patch.dict(table, change):
                    self.assertEqual(self.check(slots=self.slots_for()), [DIFFER_FINDING.format(line=line_of(marker))])
                    self.assertEqual(constant_problems(self.recs, self.template_text), [message])
        with mock.patch.dict(CLASS_STATUS, {"existing user implementation": "compared"}):
            self.assertEqual(self.check(slots=self.slots_for()), [DIFFER_FINDING.format(line=line_of(b"None of the"))])
            self.assertEqual(constant_problems(self.recs, self.template_text), [
                "existing user implementation is compared while the screening left repositories unknown"])

    def test_constant_consistency_defects_fail(self) -> None:
        """Each broken constant relation has one exact finding, and the boundary cases pass: the status
        sentence counts only as a whole line, and a fully compared audit must drop it."""
        with mock.patch.dict(CLASS_STATUS, {"clean new implementation": "mostly"}):
            self.assertEqual(constant_problems(self.recs, self.template_text),
                             ["class 'clean new implementation' has the unknown status 'mostly'"])
        with mock.patch.dict(CLASS_STATUS, {"vendor samples": "partial"}):
            self.assertEqual(constant_problems(self.recs, self.template_text), [
                "CLASS_STATUS classes differ from REUSE_FIRST_CLASSES: missing [], extra ['vendor samples']"])
        trimmed = {k: v for k, v in CLASS_STATUS.items() if k != "installed mods"}
        with mock.patch.object(sys.modules[__name__], "CLASS_STATUS", trimmed):
            self.assertEqual(constant_problems(self.recs, self.template_text), [
                "CLASS_STATUS classes differ from REUSE_FIRST_CLASSES: missing ['installed mods'], extra []"])
        self.assertEqual(constant_problems(self.recs, self.template_text.replace(STATUS_PARTIAL, "Status: done.")),
                         [f"the template does not state: {STATUS_PARTIAL}"])
        lead_removed = self.template_text.replace("\n" + STATUS_PARTIAL + "\n", "\n\n", 1)
        self.assertIn(STATUS_PARTIAL, lead_removed, "the Reproduce list still quotes the sentence")
        self.assertEqual(constant_problems(self.recs, lead_removed),
                         [f"the template does not state: {STATUS_PARTIAL}"])
        everything = dict.fromkeys(CLASS_STATUS, "compared")
        with mock.patch.object(sys.modules[__name__], "CLASS_STATUS", everything), \
                mock.patch.dict(SCREENING_VERDICTS, {"unknown": (0, 0), "reject": (41, 42)}):
            self.assertEqual(constant_problems(self.recs, "no status sentence"), [],
                             "every class compared and nothing unknown needs no status sentence")
            self.assertEqual(constant_problems(self.recs, self.template_text),
                             [f"the template states {STATUS_PARTIAL} while every class is compared"])
        self.assertEqual(constant_problems({}, self.template_text),
                         [f"held-back counts do not add up to {TOTAL_RECEIPTS} minus 0 published"])

    def test_planted_slot_set_defects_fail(self) -> None:
        """A receipt added or removed, a slot written twice, an invalid placeholder or a name collision
        each give the exact finding."""
        extra = copy.deepcopy(self.recs)
        extra["plurano__other"] = {**copy.deepcopy(self.recs["plurano__cistula"]), "repo": "plurano/other"}
        self.assertEqual(self.check(slots=self.slots_for(extra)), [
            "data without a template slot: coverage_m18_plurano_other",
            "data without a template slot: decision_plurano_other_commit",
            "data without a template slot: decision_plurano_other_decision",
            "data without a template slot: decision_plurano_other_licence",
            "data without a template slot: decision_plurano_other_modules",
            "data without a template slot: decision_plurano_other_repo",
        ])
        fewer = {k: v for k, v in self.recs.items() if k != "vidiko__alveus"}
        self.assertEqual(self.check(slots=self.slots_for(fewer)), [
            "template slot without data: decision_vidiko_alveus_commit",
            "template slot without data: decision_vidiko_alveus_decision",
            "template slot without data: decision_vidiko_alveus_licence",
            "template slot without data: decision_vidiko_alveus_modules",
            "template slot without data: decision_vidiko_alveus_repo",
        ])
        twice = self.template_raw + b"${count_reuse}\n"
        self.assertEqual(self.check(template=twice), ["template slot used more than once: count_reuse"])
        twice_bare = self.template_raw + b"$count_reuse\n"
        self.assertEqual(self.check(template=twice_bare), ["template slot used more than once: count_reuse"])
        dollar = DOLLAR.encode()
        heading = b"# P00: reuse audit"
        for name, bad in (("lone dollar", b"# P00 " + dollar + b" reuse audit"),
                          ("name with a space", b"# P00 ${bad name} reuse audit"),
                          ("dollar at the end", heading + dollar)):
            with self.subTest(placeholder=name):
                self.assertEqual(self.check(template=self.template_raw.replace(heading, bad, 1)), [INVALID_FINDING])
        escaped = self.template_raw.replace(heading, b"# P00: costs " + dollar * 2 + b"5", 1)
        literal = self.page_raw.replace(heading, b"# P00: costs " + dollar + b"5", 1)
        self.assertEqual(self.check(template=escaped, page=literal), [], "a doubled dollar renders as one dollar")
        pairs = [(("a", "b-c"), "1"), (("a", "b_c"), "2"), (("a", "b c"), "3")]
        self.assertEqual(collect_slots(pairs), ({"a_b_c": "1"}, [
            "slot name collision: a_b_c from ('a', 'b-c') and ('a', 'b_c')",
            "slot name collision: a_b_c from ('a', 'b-c') and ('a', 'b c')"]))
        clash = copy.deepcopy(self.recs)
        clash["plurano__cistula"]["repo"] = "plurano/a-b"
        clash["plurano__amussis"]["repo"] = "plurano/a_b"
        with self.assertRaises(ValueError) as caught:
            self.slots_for(clash)
        self.assertEqual(str(caught.exception).count("slot name collision: "), 5)
        self.assertTrue(str(caught.exception).startswith(
            "slot name collision: decision_plurano_a_b_repo from ('decision', 'plurano/a_b', 'repo') "
            "and ('decision', 'plurano/a-b', 'repo')"))

    def test_planted_label_renames_fail(self) -> None:
        """Labels are slots: a cluster renamed to hyphens keeps its slot names but changes the page at its row,
        and a class row label swapped for another class's slot is used twice, leaves its own data unused and
        is out of place in its row."""
        renamed = copy.deepcopy(self.recs)
        cluster = clusters_of(renamed["incumbent-autodrive"])[0]
        old = str(cluster["cluster"])
        cluster["cluster"] = old.replace("_", "-")
        self.assertNotEqual(cluster["cluster"], old)
        self.assertEqual(set(self.slots_for(renamed)), set(self.slots))
        line = self.page_raw.count(b"\n", 0, self.page_raw.index(f"`{old}`".encode())) + 1
        self.assertEqual(self.check(slots=self.slots_for(renamed)), [DIFFER_FINDING.format(line=line)])
        own, other = "${class_installed_mods}", "${class_native_documented_functionality}"
        swapped = self.template_text.replace(own, other, 1)
        number = swapped.splitlines().index(next(x for x in swapped.splitlines() if x.startswith(f"| {other}") and
                                                 "status_installed_mods" in x)) + 1
        self.assertEqual(self.check(template=swapped.encode("utf-8")), [
            "data without a template slot: class_installed_mods",
            "template slot used more than once: class_native_documented_functionality",
            f"template line {number}: slots out of place: class_native_documented_functionality, "
            "status_installed_mods",
        ])

    def test_slots_out_of_place_in_a_row_fail(self) -> None:
        """Swapping the commit and decision slots of one Decisions row gives exactly one finding naming that
        line and its slots in their new order; the slot sets still match the data."""
        commit, decision = "${decision_vidiko_alveus_commit}", "${decision_vidiko_alveus_decision}"
        lines = self.template_text.splitlines(keepends=True)
        number = next(i for i, x in enumerate(lines, start=1) if commit in x)
        swapped_line = lines[number - 1].replace(commit, "@@", 1).replace(decision, commit, 1).replace("@@", decision)
        planted = "".join(lines[:number - 1] + [swapped_line] + lines[number:])
        self.assertEqual(row_slot_problems(self.template_text), [])
        self.assertEqual(self.check(template=planted.encode("utf-8")), [
            f"template line {number}: slots out of place: decision_vidiko_alveus_repo, "
            "decision_vidiko_alveus_decision, decision_vidiko_alveus_modules, decision_vidiko_alveus_commit, "
            "decision_vidiko_alveus_licence"])

    def test_render_refuses_missing_data_and_invalid_placeholders(self) -> None:
        """render_template raises KeyError for a slot without data and ValueError for an invalid placeholder,
        and never leaves a placeholder in the output (substitute, not safe_substitute)."""
        self.assertEqual(render_template("a ${x} b", {"x": "1"}), "a 1 b")
        self.assertEqual(render_template("a $$ b", {}), "a " + DOLLAR + " b")
        with self.assertRaises(KeyError) as missing:
            render_template("a ${x} b", {})
        self.assertEqual(missing.exception.args, ("x",))
        with self.assertRaises(ValueError):
            render_template("a " + DOLLAR + " b", {})

    def test_page_and_template_bounds(self) -> None:
        """Page and template at MAX_PAGE_BYTES pass; one byte more gives the size finding; bytes that are
        not UTF-8 give the UTF-8 finding; a read stops one byte past the bound."""
        # Words of 99 bytes and a space keep the never-publish scan linear; still exactly MAX_PAGE_BYTES.
        at_bound = (b"y" * 99 + b" ") * (MAX_PAGE_BYTES // 100)
        self.assertEqual(file_problems(at_bound, at_bound, {}), [])
        self.assertEqual(file_problems(at_bound + b"y", at_bound, {}), [PAGE_SIZE_FINDING])
        self.assertEqual(file_problems(at_bound, at_bound + b"y", {}), [TEMPLATE_SIZE_FINDING])
        self.assertEqual(file_problems(at_bound + b"y", at_bound + b"y", {}), [TEMPLATE_SIZE_FINDING])
        self.assertEqual(PAGE_SIZE_FINDING, "reuse audit page exceeds 100000 bytes")
        self.assertEqual(TEMPLATE_SIZE_FINDING, "reuse audit template exceeds 100000 bytes")
        self.assertEqual(file_problems(b"\xff", b"y", {}), [PAGE_UTF8_FINDING])
        self.assertEqual(file_problems(b"y", b"\xff", {}), [TEMPLATE_UTF8_FINDING])
        accented = "café"
        self.assertEqual(file_problems(accented.encode("latin-1"), accented.encode("utf-8"), {}), [PAGE_UTF8_FINDING])
        self.assertEqual(file_problems(accented.encode("utf-8"), accented.encode("utf-8"), {}), [])
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "long.bin"
            path.write_bytes(b"z" * (MAX_PAGE_BYTES + 50))
            self.assertEqual(len(read_bounded(path)), MAX_PAGE_BYTES + 1)
            path.write_bytes(b"z" * MAX_PAGE_BYTES)
            self.assertEqual(len(read_bounded(path)), MAX_PAGE_BYTES)

    def test_page_scan_finds_private_values(self) -> None:
        """A private value on a page that equals its template is the only finding; a differing page
        reports the difference first and the value second; a plain page has none."""
        value = joined("/ho", "me/someone")
        self.assertEqual(page_problems(f"see {value} and x".encode(), f"see {value} and " + "${slot}", {"slot": "x"}),
                         ["never-publish value of length 13 in the page"])
        self.assertEqual(page_problems(b"see there and x", "see there and ${slot}", {"slot": "x"}), [])
        self.assertEqual(page_problems(f"see {value}".encode(), "see something", {}), [
            DIFFER_FINDING.format(line=1), "never-publish value of length 13 in the page"])

    def test_duplicate_json_key_is_refused(self) -> None:
        """A JSON object with a repeated key is refused."""
        with self.assertRaises(ValueError) as caught:
            json.loads('{"decision": "reuse", "decision": "reject"}', object_pairs_hook=unique_object)
        self.assertEqual(str(caught.exception), "duplicate key: decision")


if __name__ == "__main__":
    unittest.main()
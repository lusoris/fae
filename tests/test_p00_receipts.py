# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for the P00 reuse receipts and their summary page.

Checks every JSON file under docs/p00/receipts against the receipt template,
the module registry and the published issue snapshots under docs/p00/issues,
and checks that the tables in docs/p00/reuse-audit.md match the receipts and
add up. Planted defects show that each check fails when it should.
"""

from __future__ import annotations

import collections
import copy
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECEIPTS = ROOT / "docs" / "p00" / "receipts"
SNAPSHOTS = ROOT / "docs" / "p00" / "issues"
DOC = ROOT / "docs" / "p00" / "reuse-audit.md"
TEMPLATE = ROOT / "handoff" / "registries" / "reuse-receipt-template.json"
MODULES = ROOT / "handoff" / "registries" / "modules.json"

DECISIONS = frozenset({"reuse", "adapt", "external_reference", "reject", "unknown"})
NEEDS_MODULE = frozenset({"reuse", "adapt", "external_reference"})
EXPECTED_STEMS = frozenset({
    "incumbent-autodrive", "incumbent-courseplay", "lusoris__rhizomorph", "plurano__amussis",
    "plurano__cistula", "tekmora__epitrop", "vidiko__alveus",
})
TOTAL_RECEIPTS = 14
MAX_RECEIPTS = 64
MAX_LIST = 1000
MAX_SNAPSHOT_LINES = 2000
COMMIT = re.compile(r"[0-9a-f]{40}")
ISSUE_ROW = re.compile(r"issues\.tsv:([1-9][0-9]*)")
SNAPSHOT_HEADER = "number\tstate\tcomments\tcreated"
SNAPSHOT_ROW = re.compile(r"([1-9][0-9]*)\t(open|closed)\t([0-9]+)\t([0-9]{4}-[0-9]{2}-[0-9]{2})")
LICENCE = re.compile(r"[A-Za-z0-9.+-]+")
RAN_AND_PASSED = re.compile(r":\s*passed\b")
NEVER_PUBLISH = re.compile(
    r"7656119[0-9]{10}"
    r"|/home/[^\s/]+|/Users/[^\s/]+|(?i:[a-z]:\\+users\\+)|(?i:%userprofile%)|(?i:steamuser)"
    r"|(?<![\w~/.-])~/|\$\{?HOME\b|(?<![\w.:/-])/root(?:/|\b)"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+"
)
DECISION_ROW = re.compile(
    r"^\| `([\w.-]+/[\w.-]+)` \| `([0-9a-f]{12})` \| ([^|]+?) \| (\w+) \| ([^|]+?) \|", re.M
)
CLUSTER_ROW = re.compile(
    r"^\| (\w+) \| `(\w+)` \| ([0-9]+) \| ([0-9]+) \| ([0-9, ]+) \|", re.M
)
COVERAGE_ROW = re.compile(r"^\| (M[0-9]{2}) [^|]*\| ([^|]*) \|$", re.M)
UNCOVERED = re.compile(r"^No fleet candidate in a published receipt: ((?:M[0-9]{2}, )*M[0-9]{2})\.$", re.M)
ORG_ROW = re.compile(r"^\| (lusoris|plurano|tekmora|vidiko|Total) \| ([0-9]+) \| ([0-9]+) \|$", re.M)
VERDICT_ROW = re.compile(r"^\| (deep|reject|unknown) \([^|)]*\) \| ([0-9]+) \| ([0-9]+) \|$", re.M)
HELD_ROW = re.compile(r"^\| (public|private) \| ([0-9]+) \| ([0-9]+) \| ([0-9]+) \|$", re.M)
COUNT_ROW = re.compile(r"^\| `(\w+)` \| ([0-9]+) \|$", re.M)
CLASS_ROW = re.compile(r"^\| ([a-zA-Z][^|`]*?) \| (compared|partial|not compared) \| [^|]+ \|$", re.M)
COMPARISON_CLASSES = frozenset({
    "existing user implementation", "native documented functionality", "AutoDrive and Courseplay",
    "forks of AutoDrive and Courseplay", "installed mods", "established external references",
    "clean new implementation",
})
STATUS_PARTIAL = "Status: partial, not yet the reuse gate."
INCUMBENTS = {"AutoDrive": "incumbent-autodrive", "Courseplay": "incumbent-courseplay"}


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


def receipt_problems(rec: dict, stem: str, keys: list, modules: set) -> list:
    """Return every problem found in one receipt; empty means it passes."""
    out = [f"missing key: {k}" for k in keys if k not in rec]
    out += [f"extra key: {k}" for k in rec if k not in keys]
    if rec.get("schema") != "handoff-v1":
        out.append(f"schema {rec.get('schema')!r} is not handoff-v1")
    if rec.get("decision") not in DECISIONS:
        out.append(f"decision {rec.get('decision')!r} not in {sorted(DECISIONS)}")
    if not isinstance(rec.get("commit"), str) or not COMMIT.fullmatch(rec["commit"]):
        out.append(f"commit {rec.get('commit')!r} is not 40 lowercase hex digits")
    ids = rec.get("module_ids")
    if not isinstance(ids, list) or any(m not in modules for m in ids):
        out.append(f"module_ids {ids!r} not all in modules.json")
    elif rec.get("decision") in NEEDS_MODULE and not ids:
        out.append(f"decision {rec.get('decision')} names no module")
    tests = rec.get("test_commands_and_results")
    if rec.get("decision") == "reuse" and not (
            isinstance(tests, list) and any(isinstance(t, str) and RAN_AND_PASSED.search(t) for t in tests)):
        out.append("decision reuse needs a test command that ran and passed")
    for key in ("license_and_provenance", "reviewer"):
        if not isinstance(rec.get(key), str) or not rec[key].strip():
            out.append(f"{key} is empty")
    hit = NEVER_PUBLISH.search(json.dumps(rec, ensure_ascii=False))
    if hit:
        out.append(f"never-publish value of length {len(hit.group(0))}")
    return out + identity_problems(rec, stem) + cluster_problems(rec)


def section(text: str, heading: str) -> str:
    """Return one level-2 section of the page, heading included; empty when it is missing."""
    start = text.find(f"\n{heading}\n")
    if start < 0:
        return ""
    end = text.find("\n## ", start + 1)
    return text[start:] if end < 0 else text[start:end]


def decision_problems(text: str, recs: dict) -> list:
    """Mismatches between the decision table (licence included) and the receipts."""
    want = {
        r["repo"]: (r["commit"][:12], ", ".join(r["module_ids"]) or "none", r["decision"], licence(r))
        for r in recs.values()
    }
    rows = DECISION_ROW.findall(text)
    got = {repo: (commit, mods, decision, lic) for repo, commit, mods, decision, lic in rows}
    out = ["decision table names a repository twice"] if len(rows) != len(got) else []
    out += [f"decision row missing: {repo}" for repo in sorted(set(want) - set(got))]
    out += [f"decision row without receipt: {repo}" for repo in sorted(set(got) - set(want))]
    out += [f"decision row differs: {repo} {got[repo]} != {want[repo]}"
            for repo in sorted(set(want) & set(got)) if got[repo] != want[repo]]
    return out


def cluster_row_problems(text: str, recs: dict) -> list:
    """Mismatches between the incumbent cluster rows and the receipts, duplicates kept."""
    want = collections.Counter()
    for label, stem in INCUMBENTS.items():
        for c in clusters_of(recs.get(stem, {})):
            want[(label, c["cluster"], c.get("count"), c.get("open_count"), tuple(numbers_of(c)))] += 1
    got = collections.Counter()
    for label, cluster, count, opened, numbers in CLUSTER_ROW.findall(text):
        nums = tuple(int(n) for n in numbers.replace(" ", "").split(",") if n)
        got[(label, cluster, int(count), int(opened), nums)] += 1
    out = [f"incumbent cluster row differs from receipt: {k[0]} {k[1]}" for k in sorted(got - want, key=repr)]
    out += [f"receipt cluster has no matching row: {k[0]} {k[1]}" for k in sorted(want - got, key=repr)]
    for name, rows in (("page", got), ("receipts", want)):
        keys = [k[:2] for k in rows.elements()]
        if len(set(keys)) != len(keys):
            out.append(f"the {name} name an incumbent cluster twice")
    return out


def coverage_problems(text: str, recs: dict, modules: set) -> list:
    """Mismatches between the module coverage section and the fleet receipts' module ids."""
    body = section(text, "## Module coverage")
    want = collections.defaultdict(set)
    for stem, rec in recs.items():
        if not stem.startswith("incumbent-"):
            for module in rec.get("module_ids") or []:
                want[module].add(rec.get("repo"))
    rows = COVERAGE_ROW.findall(body)
    got = {module: set(re.findall(r"`([\w.-]+/[\w.-]+)`", cell)) for module, cell in rows}
    out = ["module coverage names a module twice"] if len(rows) != len(got) else []
    out += [f"module coverage row differs: {m}" for m in sorted(set(want) | set(got)) if want.get(m) != got.get(m)]
    gaps = ", ".join(sorted(modules - set(want)))
    if UNCOVERED.findall(body) != [gaps]:
        out.append(f"uncovered module list is not: {gaps}")
    return out


def count_problems(text: str, recs: dict) -> list:
    """Problems with the screening, held-back and published-decision count tables."""
    out = []
    orgs = {name: (int(a), int(b)) for name, a, b in ORG_ROW.findall(text)}
    if len(ORG_ROW.findall(text)) != 5 or len(orgs) != 5:
        out.append("organisation table must list four organisations and Total once each")
        orgs = {"Total": (-1, -1)}
    elif orgs["Total"] != tuple(sum(v[i] for k, v in orgs.items() if k != "Total") for i in (0, 1)):
        out.append("organisation Total row is not the sum of the organisation rows")
    verdicts = VERDICT_ROW.findall(text)
    if len(verdicts) != 3 or tuple(sum(int(row[i]) for row in verdicts) for i in (1, 2)) != orgs["Total"]:
        out.append("screening verdicts do not add up to the organisation totals")
    held = HELD_ROW.findall(text)
    if len(held) != 2 or sum(int(n) for row in held for n in row[1:]) != TOTAL_RECEIPTS - len(recs):
        out.append(f"held-back counts do not add up to {TOTAL_RECEIPTS} minus {len(recs)} published")
    want = collections.Counter(r.get("decision") for r in recs.values())
    rows = COUNT_ROW.findall(text)
    got = {decision: int(n) for decision, n in rows}
    if len(rows) != len(DECISIONS) or set(got) != DECISIONS or any(got[d] != want[d] for d in DECISIONS):
        out.append("published decision counts differ from the receipts")
    return out


def comparison_problems(text: str) -> list:
    """Every REUSE-FIRST comparison class has one status row; any open class needs the partial status line."""
    rows = CLASS_ROW.findall(section(text, "## Comparison classes"))
    got = dict(rows)
    out = []
    if len(rows) != len(got) or set(got) != COMPARISON_CLASSES:
        out.append("comparison classes table must list each REUSE-FIRST class once")
    if any(status != "compared" for status in got.values()) and STATUS_PARTIAL not in text:
        out.append("a comparison class is open but the page lacks the partial status line")
    return out


def doc_problems(text: str, recs: dict, modules: set) -> list:
    """Return mismatches between the summary page and the receipts, and inconsistent page counts."""
    out = decision_problems(text, recs) + cluster_row_problems(text, recs)
    out += coverage_problems(text, recs, modules) + count_problems(text, recs) + comparison_problems(text)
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


class ReceiptTests(unittest.TestCase):
    """The published receipts, their issue snapshots and the summary page."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the template keys, module ids, receipts, snapshots and page once."""
        cls.keys = list(load_json(TEMPLATE))
        cls.modules = {m["id"] for m in load_json(MODULES)}
        cls.recs = receipts()
        cls.snaps = {stem: read_snapshot(stem) for stem in INCUMBENTS.values()}
        cls.text = DOC.read_text(encoding="utf-8")

    def problems(self, rec: dict, stem: str = "plurano__cistula") -> list:
        """Check one receipt, and an incumbent receipt against its snapshot too."""
        out = receipt_problems(rec, stem, self.keys, self.modules)
        return out + (snapshot_problems(rec, self.snaps[stem]) if stem in self.snaps else [])

    def page(self, text: str, recs: dict | None = None) -> list:
        """Check page text against the receipts (the published ones by default)."""
        return doc_problems(text, self.recs if recs is None else recs, self.modules)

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
        """The page tables equal the receipts and its counts add up."""
        self.assertEqual(self.page(self.text), [])

    def test_page_lists_every_incumbent_cluster(self) -> None:
        """The page has one cluster row per incumbent cluster."""
        clusters = sum(len(clusters_of(self.recs[stem])) for stem in INCUMBENTS.values())
        self.assertEqual(len(CLUSTER_ROW.findall(self.text)), clusters)
        self.assertGreater(clusters, 0)

    def test_planted_receipt_defects_fail(self) -> None:
        """Each planted receipt defect is reported."""
        base = self.recs["plurano__cistula"]
        plants = {
            "missing key": lambda r: r.pop("risks"),
            "extra key": lambda r: r.update(note="x"),
            "schema": lambda r: r.update(schema="handoff-v2"),
            "decision": lambda r: r.update(decision="maybe"),
            "short commit": lambda r: r.update(commit=r["commit"][:39]),
            "upper-case commit": lambda r: r.update(commit=r["commit"].upper()),
            "unknown module": lambda r: r.update(module_ids=["M99"]),
            "adapt without module": lambda r: r.update(decision="adapt", module_ids=[]),
            "reuse without a passed test": lambda r: r.update(decision="reuse"),
            "empty reviewer": lambda r: r.update(reviewer=" "),
            "candidate id": lambda r: r.update(candidate_id="P00-plurano-other"),
            "repo": lambda r: r.update(repo="plurano/other"),
            "account id": lambda r: r["risks"].append("owner 76561190000000000"),
            "email": lambda r: r["risks"].append("mail someone@example.org"),
        }
        homes = ("/home/someone/x", "~/private/file", "$HOME/private/file", "${HOME}/x", "/root/.ssh",
                 "c:\\users\\someone", "C:\\Users\\someone", "%USERPROFILE%\\x")
        plants.update({f"home path {h}": (lambda r, h=h: r["risks"].append(f"see {h}")) for h in homes})
        for name, plant in plants.items():
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertNotEqual(self.problems(rec), [])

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
        self.assertNotEqual(snapshot_problems(rec, lines + ["1\topen\t0\t2026-01-01 /home/someone"]), [])
        flipped = [line.replace("\tclosed\t", "\topen\t") for line in lines]
        self.assertNotEqual(snapshot_problems(rec, flipped), [], "states drive the open counts")

    def test_boundaries_pass(self) -> None:
        """Values at the edge of each rule pass."""
        rec = copy.deepcopy(self.recs["vidiko__alveus"])
        self.assertEqual(rec["module_ids"], [])
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "unknown may name no module")
        rec["commit"] = "0" * 40
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "40 hex digits is the exact length")
        rec["risks"].append("version 1.25.1.0, https://example.org/home, https://example.org/root/x, "
                            "docs/root/x and a~/b")
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "versions and URL paths are not home paths")
        cistula = copy.deepcopy(self.recs["plurano__cistula"])
        cistula["decision"] = "reuse"
        cistula["test_commands_and_results"] = ["python -m pytest (Makefile:227): passed (12 tests)"]
        self.assertEqual(self.problems(cistula), [], "reuse with a passed test run passes")

    def test_planted_decision_and_cluster_rows_fail(self) -> None:
        """Each planted decision-table or cluster-row defect on the page is reported."""
        row = "| `plurano/cistula` | `eefc8fd726fc` | M18 | unknown | EUPL-1.2 |"
        cluster = "| AutoDrive | `parking_and_service` | 7 | 5 |"
        other = next(line for line in self.text.splitlines() if line.startswith("| AutoDrive | `steering"))
        self.assertIn(row, self.text)
        self.assertIn(cluster, self.text)
        plants = {
            "decision changed": self.text.replace(row, row.replace("| unknown |", "| adapt |")),
            "commit changed": self.text.replace(row, row.replace("eefc8fd726fc", "eefc8fd726fd")),
            "licence changed": self.text.replace(row, row.replace("| EUPL-1.2 |", "| MIT |")),
            "row removed": self.text.replace(row, "| removed |"),
            "count changed": self.text.replace(cluster, cluster.replace("| 7 | 5 |", "| 7 | 4 |")),
            "cluster row duplicated": self.text.replace(other, next(
                line for line in self.text.splitlines() if line.startswith(cluster))),
            "account id": self.text + "\nowner 76561190000000000\n",
            "home path": self.text + "\nsee ~/notes\n",
        }
        for name, text in plants.items():
            with self.subTest(plant=name):
                self.assertNotEqual(self.page(text), [])
        found = self.page(plants["count changed"])
        self.assertIn("incumbent cluster row differs from receipt: AutoDrive parking_and_service", found)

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

    def test_planted_count_and_coverage_defects_fail(self) -> None:
        """Each planted count, coverage or comparison-class defect on the page is reported."""
        plants = {
            "held-back count": ("| public | 2 | 0 | 1 |", "| public | 2 | 0 | 2 |"),
            "organisation count": ("| lusoris | 21 | 26 |", "| lusoris | 22 | 26 |"),
            "verdict count": ("| 39 | 31 |", "| 38 | 31 |"),
            "decision count": ("| `unknown` | 2 |", "| `unknown` | 3 |"),
            "coverage row": ("| M18 lab | `plurano/cistula`", "| M18 lab | `plurano/amussis`"),
            "uncovered list": (": M01, M02,", ": M02,"),
            "comparison class removed": ("| installed mods |", "| installed modules |"),
            "partial status removed": (STATUS_PARTIAL, "Status: complete."),
        }
        for name, (old, new) in plants.items():
            with self.subTest(plant=name):
                self.assertIn(old, self.text)
                self.assertNotEqual(self.page(self.text.replace(old, new, 1)), [])
        fewer = {k: v for k, v in self.recs.items() if k != "vidiko__alveus"}
        text = "\n".join(line for line in self.text.splitlines() if "`vidiko/alveus`" not in line)
        self.assertNotEqual(self.page(text, fewer) + set_problems(fewer), [])

    def test_duplicate_json_key_is_refused(self) -> None:
        """A JSON object with a repeated key is refused."""
        with self.assertRaises(ValueError):
            json.loads('{"decision": "reuse", "decision": "reject"}', object_pairs_hook=unique_object)


if __name__ == "__main__":
    unittest.main()

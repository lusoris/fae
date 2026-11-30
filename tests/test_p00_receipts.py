# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for the P00 reuse receipts and their summary page.

Checks every JSON file under docs/p00/receipts against the receipt template
and the module registry, and checks that the decision and incumbent tables
in docs/p00/reuse-audit.md match the receipts. Planted defects show that each
check fails when it should.
"""

from __future__ import annotations

import copy
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECEIPTS = ROOT / "docs" / "p00" / "receipts"
DOC = ROOT / "docs" / "p00" / "reuse-audit.md"
TEMPLATE = ROOT / "handoff" / "registries" / "reuse-receipt-template.json"
MODULES = ROOT / "handoff" / "registries" / "modules.json"

DECISIONS = frozenset({"reuse", "adapt", "external_reference", "reject", "unknown"})
NEEDS_MODULE = frozenset({"reuse", "adapt", "external_reference"})
MAX_RECEIPTS = 64
MAX_LIST = 1000
COMMIT = re.compile(r"[0-9a-f]{40}")
ISSUE_ROW = re.compile(r"issues\.tsv:([1-9][0-9]*)")
NEVER_PUBLISH = re.compile(
    r"7656119[0-9]{10}"
    r"|/home/[^\s/]+|/Users/[^\s/]+|[A-Za-z]:\\+Users\\+|(?i:steamuser)"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+"
)
DECISION_ROW = re.compile(
    r"^\| `([\w.-]+/[\w.-]+)` \| `([0-9a-f]{12})` \| ([^|]+?) \| (\w+) \| ([^|]+?) \|", re.M
)
CLUSTER_ROW = re.compile(
    r"^\| (\w+) \| `(\w+)` \| ([0-9]+) \| ([0-9]+) \| ([0-9, ]+) \|", re.M
)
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
    """Problems with incumbent issue clusters and their snapshot rows."""
    clusters = [c for c in rec.get("benchmark_receipts", [])[:MAX_LIST] if isinstance(c, dict) and "cluster" in c]
    out = []
    for c in clusters:
        numbers = c.get("issue_numbers")
        if not isinstance(numbers, list) or not all(isinstance(n, int) and n > 0 for n in numbers):
            out.append(f"cluster {c['cluster']}: issue_numbers must be positive integers")
            continue
        if len(set(numbers)) != len(numbers) or c.get("count") != len(numbers):
            out.append(f"cluster {c['cluster']}: count {c.get('count')} != {len(set(numbers))} distinct issues")
        if not isinstance(c.get("open_count"), int) or not 0 <= c["open_count"] <= len(numbers):
            out.append(f"cluster {c['cluster']}: open_count {c.get('open_count')} outside 0..{len(numbers)}")
    if clusters:
        rows = rec.get("files_and_lines", [])
        cited = sum(len(c.get("issue_numbers") or []) for c in clusters)
        if len(rows) != cited or not all(isinstance(r, str) and ISSUE_ROW.fullmatch(r) for r in rows):
            out.append(f"files_and_lines must be {cited} issues.tsv:<line> rows, one per cited issue")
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
    for key in ("license_and_provenance", "reviewer"):
        if not isinstance(rec.get(key), str) or not rec[key].strip():
            out.append(f"{key} is empty")
    hit = NEVER_PUBLISH.search(json.dumps(rec, ensure_ascii=False))
    if hit:
        out.append(f"never-publish value of length {len(hit.group(0))}")
    return out + identity_problems(rec, stem) + cluster_problems(rec)


def doc_problems(text: str, recs: dict) -> list:
    """Return mismatches between the summary page tables and the receipts."""
    out = []
    want = {
        r["repo"]: (r["commit"][:12], ", ".join(r["module_ids"]) or "none", r["decision"])
        for r in recs.values()
    }
    rows = DECISION_ROW.findall(text)
    got = {repo: (commit, mods, decision) for repo, commit, mods, decision, _ in rows}
    if len(rows) != len(got):
        out.append("decision table names a repository twice")
    out += [f"decision row missing: {repo}" for repo in sorted(set(want) - set(got))]
    out += [f"decision row without receipt: {repo}" for repo in sorted(set(got) - set(want))]
    out += [f"decision row differs: {repo} {got[repo]} != {want[repo]}"
            for repo in sorted(set(want) & set(got)) if got[repo] != want[repo]]
    want_c = {}
    for label, stem in INCUMBENTS.items():
        for c in recs.get(stem, {}).get("benchmark_receipts", [])[:MAX_LIST]:
            if isinstance(c, dict) and "cluster" in c:
                want_c[(label, c["cluster"])] = (c["count"], c["open_count"], tuple(c["issue_numbers"]))
    got_c = {}
    for label, cluster, count, opened, numbers in CLUSTER_ROW.findall(text):
        nums = tuple(int(n) for n in numbers.replace(" ", "").split(",") if n)
        got_c[(label, cluster)] = (int(count), int(opened), nums)
    differ = sorted(k for k in set(got_c) | set(want_c) if got_c.get(k) != want_c.get(k))
    out += [f"incumbent cluster row differs from receipt: {label} {cluster}" for label, cluster in differ]
    hit = NEVER_PUBLISH.search(text)
    if hit:
        out.append(f"never-publish value of length {len(hit.group(0))} in the page")
    return out


class ReceiptTests(unittest.TestCase):
    """The published receipts and the summary page."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the template keys, module ids, receipts and page once."""
        cls.keys = list(load_json(TEMPLATE))
        cls.modules = {m["id"] for m in load_json(MODULES)}
        cls.recs = receipts()
        cls.text = DOC.read_text(encoding="utf-8")

    def problems(self, rec: dict, stem: str = "plurano__cistula") -> list:
        """Check one receipt against the loaded template and modules."""
        return receipt_problems(rec, stem, self.keys, self.modules)

    def test_every_receipt_passes(self) -> None:
        """Every published receipt has no problems."""
        for stem, rec in self.recs.items():
            with self.subTest(receipt=stem):
                self.assertEqual(self.problems(rec, stem), [])

    def test_page_matches_receipts(self) -> None:
        """The page tables equal the receipts."""
        self.assertEqual(doc_problems(self.text, self.recs), [])

    def test_page_lists_every_incumbent_cluster(self) -> None:
        """The page has one cluster row per incumbent cluster."""
        clusters = sum(
            1 for stem in INCUMBENTS.values()
            for c in self.recs[stem]["benchmark_receipts"] if "cluster" in c
        )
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
            "reuse without module": lambda r: r.update(module_ids=[]),
            "empty reviewer": lambda r: r.update(reviewer=" "),
            "candidate id": lambda r: r.update(candidate_id="P00-plurano-other"),
            "repo": lambda r: r.update(repo="plurano/other"),
            "home path": lambda r: r["risks"].append("see /home/someone/x"),
            "account id": lambda r: r["risks"].append("owner 76561190000000000"),
            "email": lambda r: r["risks"].append("mail someone@example.org"),
        }
        for name, plant in plants.items():
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertNotEqual(self.problems(rec), [])

    def test_planted_cluster_defects_fail(self) -> None:
        """Each planted incumbent cluster defect is reported."""
        base = self.recs["incumbent-autodrive"]
        stem = "incumbent-autodrive"
        plants = {
            "count": lambda r: r["benchmark_receipts"][0].update(count=99),
            "open above count": lambda r: r["benchmark_receipts"][0].update(open_count=99),
            "negative open": lambda r: r["benchmark_receipts"][0].update(open_count=-1),
            "repeated issue": lambda r: r["benchmark_receipts"][0]["issue_numbers"].append(
                r["benchmark_receipts"][0]["issue_numbers"][0]),
            "row dropped": lambda r: r["files_and_lines"].pop(),
            "row not a snapshot line": lambda r: r["files_and_lines"].__setitem__(0, "README.md:1"),
        }
        for name, plant in plants.items():
            with self.subTest(plant=name):
                rec = copy.deepcopy(base)
                plant(rec)
                self.assertNotEqual(self.problems(rec, stem), [])

    def test_boundaries_pass(self) -> None:
        """Values at the edge of each rule pass."""
        rec = copy.deepcopy(self.recs["vidiko__alveus"])
        self.assertEqual(rec["module_ids"], [])
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "unknown may name no module")
        rec["commit"] = "0" * 40
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "40 hex digits is the exact length")
        rec["risks"].append("version 1.25.1.0 and https://example.org/home")
        self.assertEqual(self.problems(rec, "vidiko__alveus"), [], "versions and URL paths are not home paths")

    def test_planted_page_defects_fail(self) -> None:
        """Each planted page defect is reported."""
        row = "| `plurano/cistula` | `eefc8fd726fc` | M18 | reuse |"
        cluster = "| AutoDrive | `parking_and_service` | 7 | 5 |"
        self.assertIn(row, self.text)
        self.assertIn(cluster, self.text)
        plants = {
            "decision changed": self.text.replace(row, row.replace("| reuse |", "| adapt |")),
            "commit changed": self.text.replace(row, row.replace("eefc8fd726fc", "eefc8fd726fd")),
            "row removed": self.text.replace(row, "| removed |"),
            "count changed": self.text.replace(cluster, cluster.replace("| 7 | 5 |", "| 7 | 4 |")),
            "account id": self.text + "\nowner 76561190000000000\n",
        }
        for name, text in plants.items():
            with self.subTest(plant=name):
                self.assertNotEqual(doc_problems(text, self.recs), [])

    def test_duplicate_json_key_is_refused(self) -> None:
        """A JSON object with a repeated key is refused."""
        with self.assertRaises(ValueError):
            json.loads('{"decision": "reuse", "decision": "reject"}', object_pairs_hook=unique_object)


if __name__ == "__main__":
    unittest.main()

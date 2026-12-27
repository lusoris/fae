# Research archive v0.48: import and reconciliation record

This record supersedes the v0.48 gap that
[handoff/receipts/RECOVERY.md](../../handoff/receipts/RECOVERY.md) and the
"Important archive limitation" section of
[handoff/README.md](../../handoff/README.md) describe. Both files stay
byte-identical to the handoff manifest, so they still say the cumulative
v0.48 archive is missing. As of 2026-11-30 its bytes are present on the
maintainer's workstation and verified. Read this file in place of those two
passages.

## What is present

| Field | Value |
| :--- | :--- |
| Archive | `FAE-research-v0.48.zip` |
| Size | 1,642,293 bytes |
| sha256 | `cd76817b8b350e9891b72adecfe9ee4c8ac76e9448448179e768accd82d3bd54` |
| Members | 377 files under one folder `FAE-research-v0.48/` (163 Markdown, 154 JSON, 60 Python), 7,311,210 bytes uncompressed |
| Member receipt | [v048-members.tsv](v048-members.tsv): name, bytes and sha256 for each of the 377 members |
| Reconcile report | [v048-reconcile.json](v048-reconcile.json), written by `tools/research_import/reconcile.py` |

The size matches the Library listing that RECOVERY.md recorded. The archive
itself is not committed. It is held locally in two places, both ignored by
git:

- `.workingdir/evidence/research-v048/FAE-research-v0.48.zip`, the evidence
  copy.
- `handoff/imports/cd76817b8b35…/`, written by the pack's own
  `handoff/tools/import_archive.py`. It holds `original.zip`, `extracted/`
  and `receipt.json`, which records 377 entries, the sha256 above and the
  status "imported, not reconciled or executed".

This record carries the hashes and the reconciliation. The research text
itself is published under `research/v0.48/`, outside `handoff/`; see
[Published text](#published-text).

## Published text

[research/v0.48/](../../research/v0.48/README.md) holds 317 of the 377
members byte for byte: all 163 Markdown and 154 JSON files, at their archive
paths without the `FAE-research-v0.48/` folder.

The 60 Python files (experiment oracles under `experiments/`, helpers under
`tooling/`) are not published yet. The pre-push docstring check counts every
Python function in a change and cannot yet excuse a single file, and adding
docstrings would break the receipt. They follow in a later change once that
check honours per-file exceptions declared in `.standards.yaml`. Until then,
`research/v0.48/manifest.json` lists 60 hashes for files that are not in
this repository.

Check the published tree, then scan it:

```sh
python3 -I tools/research_import/check_tree.py --members docs/research/v048-members.tsv \
    --tree research/v0.48 --prefix FAE-research-v0.48/ --pending .py
python3 -I tools/research_import/content_scan.py --tree research/v0.48
```

- `check_tree.py` reported 317 matched, 60 pending, and 0 missing,
  differing, extra or symlinked files.
- `content_scan.py` found no SteamID, email address, home path, savegame
  licence field, token, private IPv4 address or Lua code in the 317 files.
  A second run with private terms (`--extra`, a file git ignores) found
  none either.
- [REUSE.toml](../../REUSE.toml) annotates `research/**` as EUPL-1.2. The
  archive's README says the FAE licence is not decided; that line predates
  the EUPL-1.2 choice for this repository.
- Line 293 of `research/v0.48/manifest.json` is the sha256 of
  `research/18-runtime-api-evidence.md`. gitleaks reads it as a generic API
  key. [.standards.yaml](../../.standards.yaml) excuses that file and rule
  (HISS-12, expires 2027-03-30) instead of editing the record.

## Reproduce

With the archive at `<zip>`:

```sh
python3 -E -s handoff/tools/import_archive.py <zip>
python3 -I handoff/tools/verify.py
python3 -I tools/research_import/reconcile.py --archive <zip> \
    --members docs/research/v048-members.tsv --out docs/research/v048-reconcile.json
git restore handoff/registries/research.sqlite3
```

- `import_archive.py` runs with `-E -s` rather than `-I`. It imports its
  sibling `build_index.py`, and `-I` drops the script's own folder from the
  module path. The script folder is the tracked `handoff/tools/`; archive
  content is only read, never imported or run.
- `verify.py` checks the 123 manifest rows. After the import it reported
  `"checked": 123, "errors": []`.
- `reconcile.py` reads members straight from the ZIP and extracts nothing.
- The import also rebuilds the tracked search index
  `handoff/registries/research.sqlite3` (2,965,504 to 33,050,624 bytes). The
  last command restores the delivered bytes so `handoff/` stays unchanged.
  Rebuild the index locally when you need to search v0.48, and do not commit
  it.

## Archive integrity

The archive ships its own `manifest.json` with a sha256 for every other
member. All 376 listed hashes match the actual members. No listed file is
missing and none is changed. The only unlisted member is `manifest.json`
itself.

## Reconciliation against the handoff evidence

Every file under `handoff/evidence/` was compared with the 377 members, first
by sha256 and then by file name:

| Evidence set | Files | Byte-identical in v0.48 | Same name, different bytes | Absent |
| :--- | ---: | ---: | ---: | ---: |
| `recovered-early/` (34 early records) | 34 | 28 | 6 | 0 |
| `recent/` (v0.43–v0.47 delta chain) | 65 | 0 | 5 | 60 |
| `interrupted-XLVIII/` (local audit overlays) | 7 | 0 | 0 | 7 |

### Early records

28 of the 34 recovered early records are in v0.48 byte for byte. The other
six exist in v0.48 under the same name and are newer versions there:

| Early record | v0.48 member | Lines early → v0.48 |
| :--- | :--- | :--- |
| `03-architecture.md` | `design/03-architecture.md` | 72 → 53 (2 lines added, 21 removed) |
| `10-sources.md` | `research/10-sources.md` | 772 → 1478 (706 added) |
| `12-deduplication.md` | `design/12-deduplication.md` | 75 → 78 (3 added) |
| `43-research-completeness.md` | `research/43-research-completeness.md` | 77 → 97 (20 added) |
| `gameplay-discovery.json` | `registers/gameplay-discovery.json` | 614 → 1704 |
| `research-frontier.json` | `registers/research-frontier.json` | 518 → 1183 |

v0.48 is therefore the preferred source for the early records, as
handoff/README.md asks. Its member paths keep the original folders
(`design/`, `research/`, `registers/`) that the flat `recovered-early/`
folder lost.

### The v0.43–v0.47 delta chain is a separate branch

None of the 65 delta files is in v0.48. The 5 name matches are each delta's
own `README.md`. Both lines descend from v0.42:

- The v0.43 delta's `README.md` names v0.42 as its parent, with 1,074
  sources reported.
- v0.48's Phase XLIII record, `research/144-cold-chain-traceability-ergonomics-service.md`,
  says it screened against v0.42 and numbers its new sources from S1075.

Both lines also reuse the same phase numbers, but from Phase XLIV on they
research different subjects:

| Phase | v0.48 cumulative (README) | Delta chain (`research.md` title) |
| :--- | :--- | :--- |
| XLIII | cold chains, food traceability, occupational ergonomics, service networks | food, cold chain, work ergonomics, service and lifecycle (v0.43) |
| XLIV | extreme weather, spatial hazards, incident recovery, insurance | regional distribution, resilient networks, circular logistics, continuity (v0.44) |
| XLV | territorial engineering, shared resources, cross-property externalities | regional resource symbiosis, material quality interoperability (v0.45) |
| XLVI | distributed sensing, observability, measurement infrastructure | multifunctional landscape engineering (v0.46) |
| XLVII | health surveillance, resistance classification, treatment lifecycle | multiscale watershed engineering (v0.47) |
| XLVIII | workforce, competence, organisational continuity | not in the chain; see `interrupted-XLVIII/` |

A version number or phase label alone does not identify a record. Cite the
branch ("v0.48 cumulative" or "v0.4x delta") with every phase or version. Keep
both branches, as handoff/README.md requires. Neither replaces the other.

### Interrupted XLVIII overlays

The seven `interrupted-XLVIII/` files describe themselves as Phase XLVIII
audit overlays. None of them is in v0.48. v0.48's own Phase XLVIII covers
workforce and competence. The overlays belong to the interrupted local
audit and stay provisional evidence, as RECOVERY.md says.

### Identifiers

The handoff index pattern (`ID` in `handoff/tools/build_index.py`) finds:

- 508 identifiers in the delta chain.
- 1,254 identifiers in v0.48.
- 49 identifiers in both.

A shared identifier is not proof of the same meaning across branches. The
49 shared identifiers need a semantic check before any canonical merge.
This record merges nothing.

## Still missing

- `FAE-research-v0.42.zip` (1,298,143 bytes in the Library listing). It is the
  common parent of both branches, and its bytes are still not retrieved.
- `FAE-research-v0.47.zip` (1,576,485 bytes in the Library listing) is not
  retrieved either. v0.48 lists phases through XLVIII and carries a v0.47
  discovery reconciliation (`registers/discovery-reconciliation-v0.47.json`).
  Without the v0.47 bytes, it is not verified that v0.48 contains all of
  v0.47.
- The semantic reconciliation of the 49 shared identifiers.

## What this record does not claim

It runs no archive script and admits no dependency. It does not certify the
research, deduplicate across branches or promote any staged identifier. Every
non-claim in RECOVERY.md's last paragraph still holds.

The v0.48 README calls the project "Farm Autonomy Engine" and marks that as a
working title. That is evidence for the name question in the root
[README](../../README.md#the-name). It does not settle the question.

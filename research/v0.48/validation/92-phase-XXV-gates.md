# 92 — Phase XXV dependency qualification and lifecycle gates

Proposed acceptance gates, none marked production passed by the synthetic reference. Q-series evidence is scoped read-only source inspection.

| Gate | Required evidence | Current status |
|---|---|---|
| L-G01 | Authorized fleet census including missing private/local sources or explicit scoped exclusion | partial, 60 public unique |
| L-G02 | Stable repo/package identity, canonical module path and immutable commit/registry checksum | selected Q reads, unresolved release identity |
| L-G03 | Language-aware exact/near-miss/semantic clone corpus with false-positive review | not run |
| L-G04 | Declared vs effective feature, platform, host/build/dev/normal edges and lock provenance | selected lock excerpts, full resolution pending |
| L-G05 | Per-file SPDX, notices, license terms and combined distribution review | declared only, legal conclusion absent |
| L-G06 | Provenance and signatures verified against trusted builder and exact artifacts | not run |
| L-G07 | Reproducible build on qualified environment, isolated acquisition then locked offline build | toolchain unavailable |
| L-G08 | Consumer API/ABI and schema conformance, failure/fallback on Linux and Windows | not run |
| L-G09 | Amussis adapter identity/clock/sink/expiry and native before-effect authority | source inspected, not integrated |
| L-G10 | Tornus units/tolerances and non-claim of actual kernel, independent validation | source inspected |
| L-G11 | Saeptum admission vs actual isolation, host support, bounded teardown and optionality | source inspected, no KVM tests |
| L-G12 | Cistula atomicity/durability limits, input size caps, POSIX and Windows behavior | source inspected, no runtime tests |
| L-G13 | Horistes interface pins, check names, permissions and actual gate coverage | source inspected, no workflow run |
| L-G14 | Go path/selected dependency graph, published API, receipt compatibility | selected manifests/source, no build |
| L-G15 | Actual vulnerability scan and expiring scoped exceptions | not run |
| L-G16 | Independent integration vs shared upstream tests; preserve oracles | proposed |
| L-G17 | Reverse closure correctness including explicit unknown-input fallback | bounded known-DAG reference passed, unknown input not modeled |
| L-G18 | Cache admission key, trust, revoked/failed/skipped results; no cross-platform reuse | bounded synthetic predicate passed, cryptographic validation absent |
| L-G19 | Actual cold/warm performance, CPU/RSS, binary size, no mandatory service | not measured |
| L-G20 | Rollback, version migration and saved game/manual operation | no FS25 runtime |
| L-G21 | Single bounded intake, dedup against active/existing work, receipt and authority | proposed only |
| L-G22 | G38/G39 and actual native census review before architecture freeze | open |

No production gate passed by metadata. Two reference executions identical result artifact; no upstream or earlier experiment reruns. No private code copies or external mutations.

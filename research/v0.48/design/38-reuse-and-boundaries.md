# 38 — Reuse, replacement and build boundaries

Refines [12](12-deduplication.md), not a new architecture. All 18 owners remain. The following is provisional and subject to user license approval, runtime evidence and benchmark gates. No downstream module may import an upstream dependency's internal state as authoritative.

## Canonical disposition map

| ID | Candidate / overlapping systems | Owner | Decision and proof gate |
|---|---|---|---|
| D01 | AD/OD/CP/native road movement | M04/M14 | Delegate through adapters first; same per-channel lease; test native completion, cancellation and player takeover. Replace only demonstrated shortcomings. |
| D02 | Dubins implementations and common original | M04 | One production analytic-connection provider; preserve notices or independently implement from math; compare six families, zero/degenerate radius, wrap and symmetry against independent oracle. |
| D03 | AD sorted queue, A* linear scan, CP heap | M04 | Compare standard Rust heap and indexed alternatives; preserve directed turn-state and deterministic tie handling; separate scheduler queue semantics. |
| D04 | CP Hybrid A*, AD local search, engine navigation | M04 | One trajectory proposal contract with distinct model strategies; do not flatten reverse/articulated or 3D constraints; engine ground truth. |
| D05 | CP course geometry, Fields2Cover, geo | M03/M05 | Shared geometry and work footprints; independent coverage baseline; no duplicate polygon Boolean math in domains. |
| D06 | AD/CP traffic/proximity and reservations | M02/M07/M09 | Shared occupancy/reservations; keep independent near-term physical sensing and validator. |
| D07 | HarvestManager, CP unloader, manual-combine adapters | M08/M06/M04 | Joint global assignment, typed rendezvous, local tracker; player is an actor not an AI course clone. |
| D08 | WM executor, AD task module, CP tasks | M06/M10/M14 | Canonical job lifecycle + native adapters. A delegated action has one executable owner; import configured workflow without competing runner. |
| D09 | VDT exporters, existing dashboards, native probe | M02/M14 | Evaluate MIT exporter compatibility and extend missing fields; one mirror, one schema; separate read-only projections. |
| D10 | AD/CP fill utilities, UAL | M06/M14 | Normalize material, fill units and object identities once; physical movement and observed postconditions required. UAL transform shortcut quarantined. |
| D11 | UAL surfaces and packing, real loader plans | M03/M04/M06 | Common cargo geometry and feasible handling operations; independent licensed geometry research, no transform-based physical claims. |
| D12 | NET, AD route editor, native map | M02/M03/M04 | Native discovery first; optional offline import and human correction; provenance for every graph edge. |
| D13 | CP GPS, WayPoint GPS, native assist | M14/M04 | Consume shared route; do not run another planner/actuator writer per HUD. Manual remains first-class. |
| D14 | Realism mods and shadow models | M12/M14 | Single writer per effect; observe existing mechanics, reject conflicting providers. |
| D15 | CP-SAT/HiGHS/rich VRP/custom | M08 | One solver interface, multiple test implementations, smallest production solver set meeting gates. |
| D16 | tract/ort/LLM | M11/M13 | Shared inference resource budget; no mandatory model, no model control authority. |
| D17 | Dashboard/Studio/OBS | M17 | Read-only projections and existing encoder/OBS; separate observer/client conditional. |
| D18 | Journal/telemetry and save persistence | M06/M10/M14 | Reconcile game truth; no replay of already committed actions on reconnect. |
| D19 | Real-world backend vs game | M15/M16 | Share contracts, never share actuator permissions or privileged hidden data. |
| D20 | Independent oracles, replay/validation | M09/M18 | Intentional diversity retained; do not dedupe away independent checks. |

## Dependency entry gate

A new dependency needs: requirement ID and owner; comparison with stdlib/installed dependency; upstream commit/version and checksum; direct and transitive SPDX/license/data/asset notices; supported OS/architecture and minimum toolchain; default and selected features; build-script/network/native/runtime footprint; API lifecycle and maintainer risk; security advisories; test fixtures and benchmark including CPU memory p99; failure/fallback; upgrade policy; explicit disposition (accepted, optional, lab-only, deferred, blocked). Reject dependency if only needed for one trivial operation already implemented, unless independent validation or security justifies it. No crate count cap that would encourage poor reinvention.

Proposed CI (P00, not installed here): pinned toolchain, workspace lockfile and `cargo metadata --locked`, `cargo tree -d`, feature matrix, `cargo deny check`, `cargo vet`, file-level REUSE/SPDX and notices, SBOM of shipped artifacts including optional model packs, verified signatures and build provenance following SLSA, clean repeat build from declared sources, source/lockfile checksums. Pin CI actions to reviewed immutable commits, minimum token scopes, no secrets to untrusted PRs; build offline after reviewed dependency acquisition. Compare binaries for reproducibility and document intentional nondeterminism (signing timestamps etc.). Keep third-party assets outside core. Automated checks cannot replace legal review.

## Migration and compatibility

Release first as standalone FAE mod and optional local sidecar, not as replacement zip for AD/CP. Existing mods are opt-in providers with explicit version compatibility. Import routes and workflows non-destructively into stable IDs; map revision and provider provenance included; preserve originals. Start with read-only probe, manual job/GPS and physical transport vertical slice (P01–P07). No automated save conversion on install. Use shadow planner to compare against incumbent on same observations. Switch one capability at a time after benchmark and regression gate, reversible disable/uninstall. If optional sidecar fails, no duplicate owner or hidden resume; documented local fallback and manual takeover. No mandatory third-party mod for manual native game play; supported automation depends on installed capability and validation. Preserve free community-funded distribution, game-first scope, non-farming and Studio. FS25 runtime validation remains absent.


**Phase X scope correction:** module boundaries and dispositions in this document are provisional. Expanded discovery and appraisal take precedence over final deduplication; see [research completeness challenge](../research/43-research-completeness.md).


## Phase XVIII cross-project extension

See [69](../research/69-cross-project-reuse.md) and `registers/fleet-reuse-audit.json` for scoped authenticated GitHub census and selected API evidence. Canonical shared owners are provisional candidates; no new mandatory dependency or repository change. The proposed bounded controller intake is in `registers/controller-reuse-intake.json`. Biomimetic candidates live under existing M03–M15/M18 interfaces rather than a new autonomy engine; compare conventional nulls (70).

## Phase XXV qualification refinement

Use [91](91-dependency-and-evidence-lifecycle-refinement.md), [90](../research/90-dependency-lifecycle-and-fleet-qualification.md), `registers/fleet-qualification.json` and revised bounded intake as new evidence, not a dependency freeze. Selected immutable source receipts, actual consumer lock edges, scoped test identity and conservative change impact. G38 private/local inventory and real builds remain open; no new generic CI or agent controller.

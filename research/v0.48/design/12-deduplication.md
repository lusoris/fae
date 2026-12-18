# 12 — Deduplication and canonical module ownership

This is a design-level deduplication, not a whole-repository code clone scan. Source inventory, known overlapping responsibilities, paper family normalization and reuse decisions precede implementation. No code copied in this package. The baseline v0.1 architecture is refined below; these decisions supersede overlapping proposed module splits in [03](03-architecture.md). Canonical definitions of algorithms, capability contract, reality gaps and validation remain in their respective documents.

## Policy

- One owner per state or invariant. Other components reference stable IDs or consume events. No separate crop, route, inventory or task state machine inside every feature.
- One algorithm contract, potentially multiple interchangeable implementations. An independently written reference solver for tests is intentional diversity, not production duplication. Never dedupe distinct failure domains into a single protection layer.
- Reuse through a licensed, versioned interface when a maintained dependency already meets the contract. An algorithm paper is not a software dependency. Compare clean implementation to licensed upstream or external reference; avoid wholesale rewriting purely to use Rust.
- A modular monolith by default: shared Rust workspace, Lua adapter, one optional native service, optional separately loadable domain packs. Split process only for security, fault isolation, deployment or measured scheduling need. Avoid microservices, per-vehicle LLM agents, duplicated event buses and mandatory networking.
- Open core, local control, offline baseline, no paywall. Distribute only reviewed code/assets; MIT AD and GPLv3 CP create different derivative obligations. If importing CP code into a combined derivative, compatible GPL distribution and notices must be assessed. Keep independent interoperability boundaries and document provenance; separate processes alone are not a definitive license determination. Default license decision remains provisional until review.

## Canonical graph

| ID | Logical module | Owns | Consumes | Explicitly does not own |
|---|---|---|---|---|
| M01 | `contracts` | Units, time, identities, typed capabilities, observations, commands, schema version | Nothing domain-specific | Live world state or algorithms |
| M02 | `world` | Authoritative observation mirror, versions, topology, semantic/spatial index | M01; adapter observations | Route search, crop forecast, economic action |
| M03 | `geometry` | Coordinate transforms, polygons, collision envelopes, kinematic configuration and joint models | M01 | Game calls, task decisions |
| M04 | `motion` | Road, free-space, rail and configuration-space trajectory proposals; local tracker contracts | M01–03 | Reservations, work assignments, real actuator authority |
| M05 | `coverage` | Work footprints, swaths, headlands, work sequence candidates | M01–04 | Separate motion/collision code, economic planning |
| M06 | `operations` | Typed tasks, preconditions, effects, material/transaction journal and execution lifecycle | M01–03 | Fleet-wide optimization, native game mutation |
| M07 | `coordination` | Spatial/time/resource reservation, conflict clusters, deadlock and arbitration proposals | M01–04, M06 | Separate navigation or stock ledger |
| M08 | `planning` | Goal-to-task graph, assignment, rolling logistics, discrete-event forecasts, policy | M01–07 | Actuator calls, inventory mutation |
| M09 | `validation` | Independent plan and permission checks, conservative invariants, evidence, rejected proposals | M01–07 | General-purpose planning; physical certified safety controller |
| M10 | `runtime` | Epoch and lease lifecycle, journal recovery, scheduling, backpressure, module discovery and health | M01–09 | Second task engine or duplicate state store |
| M11 | `estimation` (optional) | Bounded parameter fitting, prediction uncertainty, model lifecycle | M01, observations and traces | Policy or protection changes |
| M12 | `agronomy` (optional) | Shadow soil/crop models, discrepancy-specific simulation extensions | M01–03, M05–06, M11 | Actual game crop state when existing mod/engine owns it |
| M13 | `assistant` (optional) | Structured intent and exception proposals, explanation | Read-only snapshot and typed goal tools | Direct commands, hidden policy changes |
| M14 | `fs25` | Documented engine integration, Lua actuation, physical state observation, server permissions, local bounded fallback | M01, approved commands; optional upstream adapters | Parallel high-level planner in each specialization |
| M15 | `sim` | Headless scenarios, backend physics/observations, faults and reference fixtures | M01; pluggable research models | Production planner logic |
| M16 | `robotics` (research only) | ROS2, sensor and authorized interfaces; initially read-only | M01; independently reviewed research models | Physical safety functions or unrestricted hardware control |
| M17 | `studio` (optional) | Observer, camera selection, overlays, replay presentation | Read-only event stream | Operational authority or invented camera-independent renderer |
| M18 | `lab` | Benchmarks, source/experiment receipts, compatibility registry, test tooling | Public contracts and all testable implementations | Runtime dependencies on research tools |

Domain packs for forestry, rail, water, aquaculture, aerial robots, loader/manipulation, crop/rotation, livestock/feed, production, energy, construction, maintenance and contracts extend M03/M04/M06/M08 interfaces; they are not separate engines. Crates may initially co-locate several modules; these are dependency/ownership boundaries, not a requirement to create 18 crates on day one. No cyclic ownership: M06 declares task/resource needs, M07 reserves, M08 proposes, M09 validates and M10 commits. Backend observations flow back to M02 and M06. The actual backend is authoritative for observed facts and effects; the native ledger is a reconciled record, not an alternative game save.

## Overlap audit and disposition

| Overlap | Disposition | Reason / evidence to obtain |
|---|---|---|
| AD / CP / native AI road and point-to-point movement | Common M04 contract; reuse existing driver adapters early; replace only measured deficiencies | Same trajectory goals; compare pinned versions and native AI on identical map |
| AD queue/open-set and CP BinaryHeap/AStar | One heap and route search primitive for new core; retain independent oracle | AD source shows array shifts/linear scan; verify hotspot before claiming speedup |
| AD / CP collision, proximity and traffic scans | Shared M02 geometry query, M07 predictive reservations, M09 independent plan check | Reactive sensing and reservation are different, keep both; no shared unsafe failure domain |
| AD / CP / Workflow Manager job states and handoffs | M06 canonical task lifecycle; existing job adapters map states, never write same actuator simultaneously | Workflow Manager already solves user-defined sequences [S06] |
| AD HarvestManager / CP unload strategy | Common rendezvous and transfer contract, M08 dispatch | Shared primary/service-unit abstraction [S43,S44] |
| AD TriggerManager / trailer utilities / CP FillLevelUtil / UAL | M06 material/affordance interface; M14 integration preserves trigger semantics; UAL adapter optional | Fill-unit amounts differ from objects; no universal teleport loading |
| AD/CP Dubins and geometry plus Fields2Cover | M03/M04 common geometry and connection interfaces, M05 coverage | Do not duplicate existing robust geometry kernels; research comparable reference |
| VDTelemetry / VDTerminal / own bridge/dashboard | Reuse existing documented telemetry channels where sufficient; extend or complement missing all-fleet authority | Existing command support centers partly on current player vehicle; fleet export cadence 5 s per docs; control bridge not proven [S07,S61] |
| Workflow Manager / FieldJobPlanner / ADAddOn | Adapter/import baseline, goal-driven scheduling in M08 | Avoid shipping competing static workflow editors by default |
| PF / rotation / climate / tire pressure / damage mods | M12 uses observed state from one enabled authority per effect | Avoid duplicate moisture/yield/damage/pressure penalties |
| Crop model ensemble / game growth | Shadow prognostics separate from active simulation; opt-in extension only | Multiple models allowed for comparison, one actual game effect owner |
| Farm dashboard / creator overlay / UI | Common public event projection, separate read-only rendering | Observer is never an authority; can disable Studio independently |
| Simulator/replay vs live engine | Same contracts; different source of observations | Replay isn't the live game and is not guaranteed visually deterministic |
| Native optimization vs LLM | Typed goal proposals, mathematical optimizer canonical | No separate per-vehicle planning or direct tool bypass |
| CP-SAT, MILP, Rust VRP, matching | One assignment/scheduling interface; choose by instance class | Independent exact oracle is not competing production state |
| ROS2 / real world vs game | Shared semantics and mathematical algorithms; separate perception and safety domain | Do not reuse privileged hidden game state or confuse game/physical safety |

## Feature and dependency rules

- `base` = FS25 adapter, capability probe, local manual controls, diagnostics and compatible native/AD/CP delegation as available. Must remain usable without a native service. Full advanced autonomy requires optional native core unless a Lua implementation is justified.
- `core-native` = M01–10 + headless contract runner; a single external local process. Export version negotiation and explicit feature capabilities. If bridge unavailable, advertise limited in-game-only capabilities; no silent loss of features.
- `domain-*` = resource/operation schemas and adapters; loaded only when supported; no brand-specific hardcoded branching in core. Unknown mods require declared capabilities or evidence.
- `realism-*` = shadow first, game-effect modifications opt-in. Detect mods/versions and effect ownership; conflicts yield explicit disabled extension or user selection.
- `local-ai` = optional estimator or language tools; resource caps and strict validated APIs.
- `studio` = separate optional observer and OBS adapter. Basic farm UI belongs to core; broadcast features do not run unless requested.
- `research-robotics` = separate build profile; no real-world motion enabled in FS25 packages.

## Pre-implementation code audit procedure

Pin exact AD, CP, forks, native docs and dependencies; inventory files and symbols with scope/provenance; create call graphs and map high-value functions to M IDs. Detect exact duplicate hashes, normalized Lua AST clones (exclude generated/vendored/test fixtures), semantic duplicates by contract and behavior, then manual review of edge cases and licenses. Record file/function locations, reason to keep or replace, known behavioral differences and tests. Establish baseline measurements, especially hot paths and failures. Do not count differently named versions as new algorithms. No automatic deletion or merging by LLM alone. This package contains a responsibility-level audit; full AST/call-graph audit and benchmark execution require pinned source checkout and actual game runtime.

## Phase II mandatory cross-cutting refinements

M06 owns the task claim and material journal; M10 owns control leases; M14 enforces game authority, input and manual override; M07 retains occupancy and reservations; M08 treats players as optional actors. M08 also owns long-horizon crop/feeding/production/finance planning through M12 and other domain model providers; FAE Plan is a view and API, not a duplicate planner. M17 remains strictly read-only. See [14](14-playable-farm.md), [15](../research/15-whole-farm-and-extended-domains.md), [16](16-presets-and-community.md). Physical material movement is an invariant in all presets. New modules may not change actual game mechanics without effect ownership and opt-in policy. These refinements supersede ambiguous older language about direct distribution or player fallback.


**Phase X scope correction:** module boundaries and dispositions in this document are provisional. Expanded discovery and appraisal take precedence over final deduplication; see [research completeness challenge](../research/43-research-completeness.md).

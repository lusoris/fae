# 03 — Architecture and data flow

## Design proposal

Rust-first core, Lua compatibility adapter, standalone deterministic test backend; later ROS 2 and high-fidelity simulation adapters. A lightweight local web dashboard is a convenience, not a dependency. Prefer one native process initially; separate workers only when isolation or profiling demands it. No cloud services required.

```mermaid
flowchart TD
  P[Player / policy / optional local LLM] --> G[Validated goal and task graph]
  W[Versioned world model] --> G
  G --> O[Rolling scheduler / reservations]
  W --> O
  O --> M[Geometric and trajectory planning]
  W --> M
  M --> V[Independent plan validator]
  V --> B[Backend adapter / command authority]
  B --> E[FS25 Lua or research simulator]
  E --> T[Telemetry / event log]
  T --> W
  T --> C[Read-only creator director]
  T --> R[Replay and benchmark]
```

The real-world backend is initially read-only or advisory. A separate, appropriately engineered safety system must independently control actual hardware before any physical motion. The core must not directly address machine actuators merely because an FS25 adapter can do so.

## Proposed crate and directory boundaries

| Module | Ownership |
|---|---|
| `fae-types` | Units, coordinate frames, timestamps, IDs, capabilities, typed uncertainty |
| `fae-world` | Immutable snapshots, spatial tiles, topological graph, observations, revisions |
| `fae-capability` | Capability registry, machine configurations, adapters, compatibility evidence |
| `fae-geometry` | Footprints, trajectories, swept volumes, terrain queries, implement articulation |
| `fae-navigation` | Road and free-space motion planning, path cache, dynamic replans |
| `fae-coverage` | Fieldwork and specialty coverage; work quality and operation footprints |
| `fae-operations` | Material flows, resources, task contracts, preconditions and execution states |
| `fae-fleet` | Dispatch, resource reservations, schedule and contention resolution |
| `fae-agronomy` | Optional domain models and reality-gap extensions |
| `fae-validation` | Plan checks and invariant enforcement; not a certified safety controller |
| `fae-learning` | Offline and bounded online estimation, model registry, inference |
| `fae-runtime` | Orchestrator, event store, deadlines, health, backpressure, configuration |
| `backends/fs25` | Lua extraction, command validation and tick control; external bridge |
| `backends/sim` | Headless abstract simulator and scenario runner |
| `backends/ros2` | Later research integration; independent hardware safety boundary |
| `creator/` | Camera events, overlay API, replay and observer orchestration |

Use explicit traits/interfaces before committing to crate splits. Prefer Cargo workspace, locked dependencies, SPDX identifiers, REUSE, CI, reproducible benchmark receipts; pin upstream baselines and inspect transitive licenses. No default dynamic plugin loading into the process.

## World model and mapping

- Persistent stable IDs linked to backend identity, save session and spawn generation. Never reuse transient numeric IDs without generation checks.
- Typed SI units; map frame and axis conventions tested for each backend. Game x/z horizontal convention must be converted explicitly; real coordinates use local ENU and referenced geodetic frame when relevant.
- Separate observed, inferred, simulated and forecast layers. Each value includes source, age, confidence, unit and revision. Unknown is not zero.
- Multi-resolution raster terrain/occupancy plus vector roads, field geometry, semantic polygons, loading poses, graph connectivity, and dynamic object index. Store clearance, width, slope and access restrictions, not just centerlines.
- Read documented road/navigation APIs [S04], map geometry, existing AD graph and CP routes. Engine capability probe first. Confirm drivable areas by controlled queries; imported roads not assumed correct. Manually mark exceptional sites. No unlicensed redistribution of game map assets.
- Incremental invalidation for terrain deformation, buildings, new equipment, field boundary changes; versions attached to paths. Prefer dirty tile update, bounded snapshot diffs and revision-aware cache.

## Execution contract

Goals → task graph → leased assignments → reserved paths → short-horizon validated commands → observed completion. Model physical actions as asynchronous, with states `proposed`, `reserved`, `accepted`, `executing`, `succeeded`, `failed`, `cancelled`, `needs_operator`. Never infer completion from an issued command. Validate postconditions, including stock delta, attachment state, implement posture and position.

Every command carries protocol version, session, authority epoch, monotonic sequence, request/idempotency ID, expected state revision, deadline, entity ID and typed parameters. Reject stale, malformed, unauthorized, unsupported or duplicate actions safely. Duplicate material/money actions must not be repeated after a crash. Persist task journal with reconciliation against authoritative save state; game autosave and sidecar database can diverge.

## Bridge and scheduling

VDTelemetry demonstrates external file-based telemetry and command ingestion [S07]. Start with atomic replace or sequence-tagged append/ack where supported; bounded polling, schema validation, path/size constraints, no blocking disk work in tick callback. Validate actual FS25 permissions and platform paths (Windows, Proton, dedicated server). Named pipe/local sockets only if supported without modifying executable or sandbox. No assumption that Lua can load arbitrary native libraries.

Game authority stays server-side (or host in single player). Local Lua owns bounded low-level control and stop, manual takeover and final state checks. Sidecar runs optimization and prediction asynchronously. Begin with suggested—not measured—rates: local control per relevant tick, telemetry 2–10 Hz by change, fleet planning on events plus periodic 0.2–2 Hz, strategic planning slower. Measure game and real clocks separately. Target p95 and p99 frame-time overhead, not average FPS alone. Slow sidecar or stale world: stop accepting new actions, drain safe tasks or pause, and reconcile on recovery. Avoid planning from obsolete snapshots.

## Storage and observability

SQLite for persistent world metadata, decisions, manifests and receipts; append-only binary/JSONL event trace for replay; compaction and retention explicit. External assets by hash. Structured logs for decisions, rejected actions and intervention cause. Avoid shared global mutable planner state; deterministic seeds and stable tie-breaks in replay mode. Never promise exact cross-platform floating-point determinism without tests. Read-only external telemetry with authenticated local dashboard; no unrestricted shell, scripting or actuator API exposed to models or stream viewers.

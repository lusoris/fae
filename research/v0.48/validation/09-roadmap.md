# 09 — Research backlog and delivery gates

## Gate 0: evidence and feasibility before rewrite

- R01: Pin AutoDrive, Courseplay and built-in AI baselines. Review licenses and scope; inspect all core files and call graphs, identify duplicates. Reproduce issue candidates from [01](../research/01-prior-art.md).
- R02: Verify actual FS25 build and supported Lua APIs: server authority, vehicle/implement introspection, collisions, map/navigation graph, AI job lifecycle, triggers, save and replication. GDN version may lag game build.
- R03: Prove local sidecar bridge with read-only telemetry, then benign game-only commands on a disposable save. Quantify polling, write atomicity, stale messages, frame time and Windows/Proton/dedicated-server behavior. No executable patches.
- R04: Inventory all game vehicle types, equipment, stationary resources, actions and mod/DLC extensions. Define reproducible inventory and capability coverage measurement, not a hand-maintained brand list.
- R05: Build source corpus: literature and open-source inventory from [01](../research/01-prior-art.md), trace exact versions, evaluate licensing; survey existing FS25 workflows, automation, realism mods and camera mods before reimplementation.
- R06: Run baseline benchmark suite with 1–100 machines where hardware/game supports that count. Establish reproducible trace format. Document impossible scenarios and observer constraints.
- R07: Research current FS25 mod distribution rules, multiplayer and platform restrictions, third-party dependencies and game asset redistribution permissions.

Exit: proven bridge or explicit Lua-only alternative, game API matrix, baseline traces, capability inventory, reviewed licenses, prioritized architecture decisions. Do not commit to Rust-side latency-critical code before R03.

## Gate 1: common world and execution foundation

- R08: Coordinate system/units, stable identity, timestamps, uncertainty, capability schema and protocol.
- R09: Spatial data structures and incremental mapping; road extraction, AD import, field geometry, obstacle bounds, loading pose inference, dynamic invalidation.
- R10: Task contracts, material flow accounting, server authority leases, persistence, idempotency and save reconciliation.
- R11: Reference implementations and benchmarks for heap, spatial index, road search, scheduling budgets; reuse over rewrite.
- R12: Universal kinematic graph with geometry calibration and attachment-aware paths; separate track/rail/manipulator models.
- R13: Local controller baseline and safe fallback in game. Compare tracking under loads, slopes, articulation and game time changes.
- R14: Compatibility adapters for existing AD/CP/PF and base-game AI; no double command authority.

Exit: end-to-end verified transport loop, manual takeover, restart recovery, deterministic traces, measured overhead and capability discovery report.

## Gate 2: autonomy and material operations

- R15: Coverage generation and field operation quality; compare Fields2Cover/CP.
- R16: Space-time reservations, conflict handling, deadlock diagnosis and dynamic replanning; test heterogeneous fleets.
- R17: Predictive harvest dispatch, synchronized moving unload, capacity/stock routing; compare greedy baseline and optimal small instances.
- R18: Generalize loading/unloading/refill/repair/parking contracts, including liquids, multi-fill types, transfer pumps, service bays, production recipes and livestock supply.
- R19: Manipulator actions for bales, pallets, logs, wheel loaders, cranes and forestry; tool-specific reach/geometry, object identity, validated postconditions.
- R20: Rail, special machinery and long-tail mod discovery; capability registry and reviewed community adapter workflow.
- R21: Strategic farm manager with crop rotation, production dependencies, maintenance, leasing and purchases; user budget/approval rules and infeasibility explanations.

Exit: independently scheduled workflows spanning fields, transport and production; growing verified matrix, no claim of total mod compatibility.

## Gate 3: realism, AI and creator mode (parallel research)

- R22: Quantify game vs real-world divergences in [02](../research/02-reality-gap.md) using paired scenarios. Prioritize gaps by impact, feasibility and cost. No duplicate PF features.
- R23: Survey precision farming, agricultural extension, soil mechanics, controlled traffic, crop models (APSIM/DSSAT/WOFOST/AquaCrop), energy and machinery economics; validate reference data, licenses and climate applicability.
- R24: Add shadow-model soil/traffic history, calibrated fuel/throughput and forecast models. Compare realism on/off before optional mod extension.
- R25: Experiment with CPU forecasting and system identification; validate across held-out vehicle configurations; model version and rollback.
- R26: Benchmark small quantized LLM vs rules for typed intent/diagnosis; adversarial and latency tests; optional local runtime.
- R27: Read-only dashboard/OBS overlay; test event-based observer camera, separate client and permissions; measure resource overhead and game licensing constraints.
- R28: Optional cinematic director and commentary; deterministic replay, recording and clear measured/predicted labels.

Exit: quantified benefits of each optional realism/AI feature, robust no-model operation, simultaneous player/observer feasibility result, no unsupported promises.

## Gate 4: real-world research pathway

- R29: Systematic global standards and legal inventory, editions, national adoptions/deviations, machine-specific requirements, road and forestry scope, AI/security/data assessment. Purchase relevant texts where necessary.
- R30: Formal operating design domain and hazard analysis; qualified safety engineering and independent review. No physical operation based on game tests.
- R31: Compare ROS 2/Gazebo, Chrono and other research simulators, geospatial data, sensor models and GNSS uncertainty. Build replay and sensor-only tests.
- R32: Study AgOpenGPS, AEF TIM, ISO 11783, ADAPT and authorized OEM interfaces; select read-only research platform and data partnership.
- R33: Validate models with recorded real farm data and operator feedback; no raw actuator control.
- R34: Prepare separate approved hardware-in-loop and supervised low-energy research program only after standards/ODD/safety gates.

## Decision log (provisional ADRs)

| ID | Decision | Revisit trigger |
|---|---|---|
| ADR-01 | Independent engine; adapters first | Evidence shows existing projects can meet full scope more efficiently |
| ADR-02 | Lua authority + optional native Rust planner | Bridge performance/platform/permission evidence |
| ADR-03 | Capability model, no brand whitelist | New domain requires additional model abstraction |
| ADR-04 | Observed state authoritative; reality-gap model modular | Measured improvement and stable APIs justify simulation extension |
| ADR-05 | Deterministic core; CPU-first optional AI | Model wins reproducible benchmarks without hurting latency/reliability |
| ADR-06 | Server authority, player takeover, observer read-only | Multiplayer API constraints |
| ADR-07 | No physical deployment from game success | Independent hardware/safety and legal program approval |
| ADR-08 | Open and offline; license TBD | Compatibility/legal review with contributors |

Next work item: R02/R03/R04 plus baseline R06, not an LLM demo. The world-model and capability probe determine whether the engine can actually deliver the proposed automation.

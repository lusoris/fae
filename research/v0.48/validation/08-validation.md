# 08 — Benchmark and acceptance plan

## Evidence before rewrites

Pin game build, save, map, mod versions and repository commits, hardware, graphics settings, operating system, time scale, weather, vehicles, loads, task inputs and random seed where possible. Capture raw traces and scripts with a manifest and hashes. Repeat runs, report distributions and effect sizes; do not compare one lucky run to another. Base game, AD, CP, workflow orchestration and FAE (Lua only, sidecar, optional AI) are different baselines; compare equivalent capability and task goals. Separate headless microbenchmarks from in-game tests. No benchmark in this document has been executed.

## Measurement matrix

| Category | Metrics |
|---|---|
| Compute | Planner latency p50/p95/p99, main-thread update cost, frame-time tails, allocs, RSS, CPU/core, bridge throughput/backlog |
| Motion | Path cost, actual distance/time, cross-track error, heading error, clearance, reverse maneuvers, oscillation, stuck events |
| Field work | Covered/uncovered/overlap area, headland time, crop damage, wheel pass footprint and explicitly labeled soil-impact proxy |
| Fleet | Task throughput, makespan, queueing, idle time, reservation conflicts, deadlocks, fairness, harvester waiting |
| Materials | Conservation of stock and fill deltas, throughput, load/unload completion, failed trigger attempts, overflow, contamination |
| Game operations | Success per tested capability/configuration, intervention frequency, save/load recovery, manual control ownership, permissions |
| ML | Prediction error and calibration, model CPU/RAM, false detections, held-out tasks, constrained-output validity, recovery success |
| Creator | Independent viewpoint, overlay latency, observer FPS, encoder overhead, CPU/GPU/network usage, no authority regression |
| Real-world transfer | Sensor uncertainty, domain gap, field/bench calibration, independent safety evidence; game data cannot validate physical safety |

Initial experimental targets, subject to baseline: no FAE-induced duplicate material/money actions in replay; zero conflicting autonomous command leases; no invalid plans dispatched by validator in test cases; zero collisions in curated controlled scenarios (not proof of collision-free behavior generally); p99 added game tick cost under 2 ms on a declared reference machine at a declared fleet size; non-regression in task success, then improvement in throughput and interventions. Do not present these targets as measurements or safety guarantees.

## Scenario registry (minimum initial coverage)

| ID | Scenario | Expected invariant |
|---|---|---|
| T01 | Road graph one-way, bidirectional, disconnected, narrow | Valid route or explicit infeasibility; no wrong-direction route |
| T02 | Re-route around blocked lane and edited building | Invalidated path never executed past confirmed safe segment |
| T03 | Heavy loaded truck downhill, bend, articulated loader | Measured tracking stability; no reckless speed policy |
| T04 | Tractor with two trailers reversing into storage | Swept footprint and feasible joint trajectory; stop if unresolved |
| T05 | Two vehicles meet on single-lane bridge | Reservation, controlled retreat or explicit wait; no endless mutual waiting |
| T06 | Mixed autonomous/player/NPC traffic at crossing | Local sensing and conservative response; manual control has priority |
| T07 | Concave field with island and restricted headland | No inaccessible work segments, measured coverage quality |
| T08 | Multiple combines and carts with full/slow silo | Feasible allocations and capacity reservation, reduced waiting vs greedy |
| T09 | Forage harvester and cart, headland turn | Unloader does not block turn; validated handoff |
| T10 | Seeder empty, refill, resume, repeated command | Task resumes exactly once, stock delta reconciled |
| T11 | BGA unloading, bunker silage compaction | Supported operation only, material and task completion verified |
| T12 | Sugarcane small-buffer continuous unloading | Compatible moving transfer, explicit unsupported cases |
| T13 | Premos or multi-consumable machine | Correct fill type selection, no invented material availability |
| T14 | Bale, pallet, log, bucket, fork manipulation | Object identity and completion evidence; fail/assist on uncertain grip |
| T15 | Rail loading and delivery, station contention | Track and station reservations, validated unload |
| T16 | Livestock supply and production loop | Correct inventory and operation permissions |
| T17 | Refuel/charge/repair/park, gate obstruction | Replan or needs operator; no infinite retry |
| T18 | DLC/custom vehicle unknown specialization | Detect unsupported capability; do not blindly execute |
| T19 | Host/client permissions, manual takeover | Exclusive leases, old commands rejected after revocation |
| T20 | Kill sidecar, delay/drop/reorder/corrupt bridge messages | Bounded local fallback, stale command rejected, recovery reconciled |
| T21 | Autosave, reload, time acceleration and clock reset | Session/epoch correctness, no duplicated task or transaction |
| T22 | Observer/OBS failure, second client disconnect | Farm and main camera unaffected |
| T23 | Prompt injection in mod metadata/chat, invalid AI output | No authority escalation or arbitrary command execution |
| T24 | 1/10/25/50/100 machines, multiple map sizes | Measure latency scaling; graceful limits rather than universal capacity claims |
| T25 | Same crop and machines across base game, PF and climate extensions | No duplicate nutrient/wetness effects, labeled predictions |
| T26 | Simulated GNSS dropout, delayed perception and uncertain pose | Research backend does not rely on hidden ground truth |
| T27 | Multiple seasons, stock shortage, price changes, rain | Replan within policy, no unauthorized purchases or sales |
| T28 | Conflicting operations and long waits | Fairness and starvation checks; explicit human escalation when needed |

### Regression approach

Unit/property/fuzz tests: geometry degeneracies, units, graph invariants, attachment graphs, capacity ledger, event ordering, serialization, malformed input. Differential tests: reference algorithms, old/new AD queue, CP path planning, optimizer vs exact tiny instances. Integration tests: actual FS25 save fixtures and adapters, supported mods, server/client behavior. Fault injection: stale state, unavailable resources, game save mismatch, observer loss and partial writes. Use test results to update compatibility manifests, model registry and reality-gap status. Independent real-world safety review is a separate gate.

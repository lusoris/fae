# 17 — Consolidated implementation plan (v0.2)

This is the current prioritized plan, superseding the delivery order in [09](09-roadmap.md) while retaining its full research backlog. [12](../design/12-deduplication.md) owns canonical module boundaries. [14](../design/14-playable-farm.md), [15](../research/15-whole-farm-and-extended-domains.md) and [16](../design/16-presets-and-community.md) add mandatory requirements. This is a research-informed provisional plan, not a claim research is exhausted. Source code audits, full literature screening, in-game testing and performance baselines remain gates, not completed tasks.

## Non-negotiable acceptance criteria

- Physical material flow by default; no FAE teleport or fictitious completed action. External native/mod instant transfers are recorded distinctly. Quantity, provenance and identity verified.
- Every eligible job is playable manually, assisted, autonomously or cooperatively where capabilities permit; unclaimed player activities remain valid. Human job claiming and authority are present in first useful release, not an add-on. Actual manual operation and world edits may change the plan without permission from FAE.
- Installed asset, action, map and DLC discovery: no brand whitelist; coverage denominators and blockers published. Universal support is an objective, not a release claim. Adapters only use documented/authorized mechanisms.
- All features free; no GPU/cloud/LLM requirement for essential operations. Lua-only base remains usable; advanced native modules optional. All real-world simulation effects are versioned and opt-in. Real-world hardware support is research only.
- One authority per actuator channel; one owner per invariant; no duplicate task/stock ledgers. Optional domains and interchangeable algorithms use common interfaces. Player manual override remains local.
- Better than AD/CP/native and newer forks on defined tasks must be demonstrated, not claimed on code language or toy experiment alone. Compare cost/quality/speed/CPU, no regression in safety-like game invariants. Retain incumbent algorithm if stronger. Publish failure cases.

## Work packages and gates

| ID | Deliverable | Depends | Exit test |
|---|---|---|---|
| P00 | Repository skeleton, research register, source provenance, version pins, licensing review, scope and test receipts | — | Reproducible test command; license decision and known unresolved sources |
| P01 | Read-only FS25 probe, inventory and capability report | P00 | Actual build/runtime samples, client/server fields, no game mutation, recorded applicable/unsupported operation types |
| P02 | Native integration experiments and IPC alternatives | P01 | Measured bridge tail latency, throughput, stale data, restart, disabled sidecar; platform-specific choice or Lua-only fallback |
| P03 | Baseline scenario harness for native, AD, CP and reviewed forks | P01 | Versioned fixtures, repeatable routes, field work and logistics measurements, known failure cases; exact reproduction if possible |
| P04 | Protocol, observed world, geometry/units/clock and authority | P01–03 | Coordinate/units tests, epoch rejection, game state reconciliation, no double ownership, documented command registry |
| P05 | Job lifecycle, player job board, manual GPS and claim/handoff | P04 | Manual driving loop with wheel/pedals, route deviation, cancel, claim race, fresh handback, no auto-resume; native UI playable without LLM |
| P06 | Road import/extraction, routing and native/AD/CP movement adapters | P04, P05 | Compare baseline routes, validated path and actual progress; dynamic obstacle/road edit test; no hidden actuator takeover |
| P07 | Physical transport vertical slice | P04–06 | Player and autonomous grain deliveries, actual source/loading/cargo/destination state, no duplication across save/restart; supply job visible |
| P08 | Multi-machine reservations and dispatch | P07 | Harvester/cart/truck, bridge/yard conflicts, heterogeneous dimensions, blocked approaches, player deviations; compare greedy vs optimizer and exact small oracle |
| P09 | Coverage and articulated geometry | P04, P06, P08 | Fields2Cover/CP comparison, irregular fields, obstacles, multiple machines, reversing/towing and actual work polygons; no unchecked trajectory |
| P10 | Loading, unloading, service and material handling library | P07–09 | Liquid, solid, bale/pallet/object, loader/crane, tool attach, trailer combinations; measured postconditions; unsupported actions remain manual |
| P11 | Whole-farm Plan | P07, P08 | Crop rotation, physical feed/stock demand, factories, contracts, budget and machine capacity, plan-only/manual use; feasible small exact instances |
| P12 | Domain expansion: forestry, rail, water, aquaculture, drones, construction, industry, emergency/service and long tail | P06–11 (per domain) | Discovery denominator, domain-specific vertical slice, handoff and save tests, documented limitations; no fictitious action |
| P13 | Realism provider registry, shadow models, presets | P04, P09–11 | Effect ownership, deterministic profile hash, PF/rotation integration, paired comparisons; opt-in simulation mutations only after proof |
| P14 | CPU prediction and optional language assistant | P07–11 | Baseline rules versus calibrated predictors/LLM, held-out configs, model timeout and schema rejection, resource caps, offline behavior |
| P15 | Studio and observer | P04, P05 | Read-only map/overlay, separate observer/camera feasibility proof, OBS and replay, no game-control escalation or unacceptable frame-time regression |
| P16 | Public beta, community adapter and regression pipeline | P05–15 (supported release scope) | Clean install/update/uninstall, save migration, compatibility matrix, localized UI, tested server authority, published metrics and limitations |
| P17 | Independent headless backend and real-world research | P04, P08–13 | Matched contracts, uncertainty/fault injection, independent safety/ODD analysis and reviewed standards; no automatic physical deployment |

P05 early is intentional: the human/automation experience is not deferred to beta. P07 is the first integrated milestone: a farmer accepts a live transport job, drives or delegates it, and an actual cargo arrives. P11 is independently usable as a read-only planning tool; can prototype earlier against fixtures. P12 is incremental, not a single release gate requiring every obscure mod. P13–15 can proceed independently once prerequisites are proven. P17 is secondary to FS25 and can begin with headless fixtures rather than actual hardware.

## Suggested workspace (logical ownership, not premature crate proliferation)

```
fae/
  docs/                 research, decisions, test and source receipts
  contracts/            versioned schemas, units, event and command protocol
  core/                 Rust world, geometry, motion, coverage, operations,
                        coordination, planning, validation, runtime
  integrations/fs25/    Lua probe, UI, authority, adapters, game operation drivers
  integrations/sim/     headless backend (research fixtures initially)
  domains/              crop, feed, forestry, industrial, energy, aerial, etc.
  optional/             estimation, local assistant, studio, realism providers
  tests/                scenarios, independent oracles, replay, runtime fixtures
  tooling/              discovery, code audit, build, benchmarks, provenance
```

Decide actual crate/process boundaries after P02; a modular monolith is sufficient initially. Rust native core is preferred, Lua game side mandatory for supported script integration; no unauthorized injection. Python research experiments can serve as independent references, not required runtime. Avoid multiple solvers bundled unnecessarily; compare library licensing, CPU costs and target support.

## Benchmark and decision matrix

For each algorithm family record candidate, independent reference, incumbent, scenarios, failure mode, measured p50/p95/p99 time, CPU/memory, quality, seeds, build hashes and license. Gate a change on reproducible improvement under representative load or a new verified function that the incumbent lacks. Establish baseline and budgets first; no claimed percentage prior to game tests. Use independent geometry and small optimization oracles. Report all failed runs and timeouts. Tests for continuous geometry and physical material custody include explicit tolerances, signed units, collision sweeps, stale observation and manual interference. Validate human usability with opt-in playtests: job discovery, manual wheel control, GPS quality, agency, workload, satisfaction, and time spent on chosen rather than forced tasks.

## Research closure protocol

No finite search proves that nothing related exists. Define scope and a cutoff (2026-11-29 for this pass); search by operation and method across publishers/DOI indexes, conference proceedings, institutional datasets, standards bodies, GitHub, official GDN/ModHub and relevant non-English terms. Include agriculture, logistics, robotics, process planning, vehicle dynamics, forestry, aquaculture, industrial handling, human factors, simulation, perception and standards; snowball references forward/backward. Record search string/date, inclusion/exclusion, evidence level, DOI/commit, duplicate family and unresolved question. Treat abstract-only evidence differently from read methods and independently reproduced experiments. Full text and license rights may require access. Continue until two documented successive discovery passes yield no new high-priority method or operation family; refresh before major release. This package is not such a systematic-review completion certificate. See [source register](../research/10-sources.md), [scientific review](../research/11-scientific-review.md) and [coverage census](../research/13-platform-and-coverage.md). Runtime discovery and safety research remain open even after literature saturation.

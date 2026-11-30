# 24 — Phase IV experimental gates, search log and integration decisions

2026-11-29. Supersedes no previous requirements. Refines v0.3 P01–P17 delivery plan and prioritizes additional research. Gate thresholds below are proposed research/acceptance definitions, not measured FS25 behavior or real machinery safety limits.

## 1. Reproducibility baseline

`python3 experiments/motion_oracle.py` runs Python stdlib synthetic yaw identification, analytical trailer reference, and stopping screen. The source includes seeds, data-generating assumptions, independent test sequences and assertions; results in `motion-results.json`. Source-level docs not runtime evidence. Keep all prior experiments. Verify reference outputs within tolerance across versions; do not require bitwise floating identity across architectures. CI should run pinned Python, compare model outcomes with tolerances, and test negative cases. Later Rust/Lua implementations compare independent oracle results. Do not use this fitted model in real machinery. Experimental calibration fits exactly a model family that generated test data with added measurement noise; an easy positive control. Require more difficult mismatched models before production.

## 2. Native measurement matrix

| Scenario family | Variables | Required traces and outcome |
|---|---|---|
| Straight, step steering and constant turns | Empty/load levels; speed bands; frame-rate/step variability | Measured pose/steering and lag; direction conventions; complete held-out drive |
| Braking/coasting | Dry/wet surfaces; empty/full; trailer/no trailer; slope directions | Stop distance distribution, delay, wheel contact/slip, input ownership; use conservative bounds |
| Hitch configurations | 0/1/2+ trailers, dolly, semitrailer, steering trailer; rigid vs articulated | Link/joint frames, signed heading, bounds, observed reverse and forward tracking; no clipping/pose teleport |
| Specialized steer | Articulated loaders, rear-steer forklifts, crab and tracked machines | Curvature and articulation response; base geometry; ability to enter/exit modes safely in game |
| Manipulation | Forklift, grapple, loader bucket, crane and excavator | Joint path, reach, actual grasp/load, clearance, custody verification and assisted handover |
| Material and terrain | Native, DynamicDrive Pro, Tractor Terrain Dynamics, Real Mud, tire pressure, Unlimited Weight; pairs by conflicting effects | Baseline and isolated deltas; map/engine build; effect ownership and restore test; no duplicate penalty |
| Crop/soil | Repeated passes, crop damage, wetness, headlands, field vs road | Game truth + separately tagged soil risk; no unapproved yield change |
| Transport infrastructure | Rail crossings, ferry, boat/harbor, water access, shared gates and narrow roads | Actual callable interface and constraints; timed occupancy and stop semantics; human fallback |
| Aerial | Available drone mod, payload, battery, refill/charge, obstacles and wind if supported | Mission/action discovery, return reserve, physical service jobs, actual coverage; no unsupported flight actuation |
| Native power and maintenance | Engine on/off, idle, acceleration, road, implement PTO/hydraulics, electric tools | Actual consumption if exposed, duty-cycle time and observed service; separate shadow energy |
| Player and multiplayer | Wheel/pedals, joystick, gamepad, keyboard, player join/takeover, latency, pause, disconnect, resume | Authority transitions, no competing actuator writes, native input responsive, invalid trajectory rejected |

Run on a dedicated copy of save and opt-in authorized environment; never change live farm's physics silently. At least a vanilla base map and one large/irregular custom map in early tests; expand to installed DLC and popular mod classes. Capture fixture seeds and licensed machine manifests, not copyrighted assets for redistribution. Scale fleet 1/5/20/50/100+ according to capacity; characterize tick budget and native engine limits. All unknown support stays manual or assisted; verify that unsupported operation cannot be advertised autonomous. No fake success or material teleport.

## 3. Acceptance gates

| Gate | Must demonstrate before promotion |
|---|---|
| IV-A observation semantics | Verified units, axis signs, clocks, raw slip semantics, age/missingness, version/role and mass reconciliation. Probe known empty/full assembly, hard attach vs trailer and cargo. Reject unverified fields. |
| IV-B model registry | Distinct config and instance keys, topology invalidation, regime drift and provider conflict. Fixture changing trailer/weight/steering mode causes stale plan rejection. No duplicated state stores. |
| IV-C geometry | Reference equations vs independent oracle, transform reflection and step convergence; recorded trajectory replay; continuous or conservative swept collision checks including all trailers and tool positions. Report near misses and false clears. |
| IV-D calibration | Separate scenario train/test, compare native/simple baseline and pooled fit, reject unexcited/saturated/missing/shifted inputs. Held-out improvement with confidence intervals and no hard-constraint regression. Candidate never directly changes active actuation. |
| IV-E controllers | Same task definitions, configs, limits, map and evaluation across native, AD, CP, FAE baseline and advanced controller where applicable. Report completion, interventions, p95/max cross-track, swept conflicts, articulation limits, reverse success, time and CPU. Accept only measured improvements with no regression in mandatory invariants; pre-register margins per case before runs. |
| IV-F effects | Game-native baseline works without realism providers. Each optional effect isolated, versioned, observable, disable/restore behavior tested. Pairwise conflict probes across overlapping mods; no stacked duplicate effects. |
| IV-G player | Human always has declared native control; handover atomically invalidates commands, assisted channels clearly visible; planner coordinates remaining jobs without punishing deviations. Keep wheel/joystick feel. |
| IV-H performance | No blocking game thread on external solve/learning; cap work, late/failed solve explicit fallback. Compare p50/p95/p99 and memory with baseline. Initial target to evaluate: ≤1 ms p95 incremental per-frame work at chosen fleet on reference host; not a promise or requirement independent of hardware. Measure bridge RTT/jitter, local tick budget, GPU/observer cost separately. |
| IV-I real-world boundary | Game coefficients tagged game, no unrestricted real actuator export. Independent physics data, sensor uncertainty, ODD, legal/safety assessment and hardware testing required before future hardware operation. |

No number of source entries or synthetic tests promotes C1 documentary candidates to runtime-supported C2/C3. Retain prior evidence ladder and original 131 operation candidates. Existing model classes are proposals, not new separate operations or guaranteed support.

## 4. Deduplication refinement

- M03 single geometry/body graph for steering, trailer chains, cargo, work footprint and manipulators. Distinct geometry projections permitted, not duplicated source of truth.
- M04 common trajectory and feasibility contract, multiple replaceable control strategies only where needed; route, local control and station alignment separate levels of same path system, not duplicate domain engines.
- M11 single estimator registry for dynamic response/ETA/consumption/work duration; preserve distinct validated parameter families and datasets. No one-size-fits-all learned model or independent per-vehicle AI process.
- M12 one shadow agronomy/soil state, multiple interchangeable model implementations; no physical mutation unless explicitly owned. Traction effects separate from agronomy and visual effects.
- M06 single physical operation/custody ledger, M07 reservation owner, M08 schedule owner; power and load predictions influence these rather than creating extra task engines. M14 game actuator authority remains exclusive.
- M15 independent headless plant and references; use existing Chrono, robotics or marine simulators as research backends when licensed and justified. No reimplementation solely because Rust is preferred.
- M09 independently validates conservative constraints; do not dedupe into predictive estimator or same unsafe failure domain. M18 research only.

No new canonical module needed. Changes map to existing work packages (see exact v0.2 P labels in 17): source/API audit and benchmark harness first; geometry/road/field and coordination next; physical operations and specialized domains; planner, realism, local AI and studio after dependable core. Avoid making all specialized motion work a prerequisite for initial useful vanilla support. Incremental slice: one manual/native/FAE-tracked transport operation in disposable save, known machine, physical load and unload, trace and authority; then extend by evidence and common interfaces. No user-facing paid features or mandatory services.

## 5. Search and evidence log (targeted, 2026-11-29)

Public web discovery with official GDN, ModHub, publisher and institutional sources. This is a screened targeted search, not a bibliographic database export. Repeated search results/mirrors consolidated; newer issue dates beyond 2026-11-29 not promoted. Full-text review and systematic snowballing remain pending. Retain all existing sources including S18/S38/S45/S47/S48/S50/S56/S86/S111 and prior cross-domain/real-world research.

| Search family | Reviewed evidence | Disposition and remaining need |
|---|---|---|
| GIANTS Wheel/WheelPhysics, Vehicle, VehicleMotor, articulated and attachable APIs | S134–S143; selected methods vs class only distinguished in source register | Strong documentary basis for probe, no guarantee of available observations or actuation in current build. Old FS19/22 results excluded. |
| GIANTS ShipSystem | S144 public class with spline containers | Not a DLC ship control API; runtime discovery remains. |
| ModHub physics, mud, terrain, tires, weight and input | S145–S151 | Candidate compatibility set; author claims, not tested. Distinguish existing game effect and shadow model. |
| Agricultural slip and predictive control | S152–S156; older S14/S15/S47/S50 | Compare simple and predictive approaches. Additional 2026/2027-dated search results not fully screened; no saturation. |
| Articulated loader rollover | S157 | Reference model for load-aware stability; no safe physical limit inferred. |
| Soil tire/tool interaction; pressure/sinkage; Chrono SCM; soil compaction | S158–S161; existing S13/S18 | Tiered model; parameters require ground tests. Terranimo/SoilFlex and modern soil-tool numerical benchmarks remain open; no full standard text reviewed. |
| DLG and Nebraska data, fuel model fits | S162–S164 | Sources for calibration, no actual machine-specific report/curve imported. Need OECD/ASABE current terms and license/measurement audit. |
| Robot IK; marine craft; UAV path/coverage | S165–S168; existing S38/S45/S48/S86/S130 | Common geometry and physical operations; actual game controls unknown. No domain-specific plant proof. |
| QP solver | S169 | Candidate reference; profile and license audit required. Compare other solvers and pure Rust options later. |
| Public agricultural sensor datasets | S170–S172 + S56 | Sensor-only backend candidates; no downloads or benchmarking. Need complete actuator/physics data, sensor noise and task logs. |

## 6. Next research passes (all remain open)

1. **Whole-farm scientific planning:** crop/grass growth, seasonal weather, soil-water balance, N/P/K/carbon, rotations, pest/disease, livestock nutrition and breeding, feed stocks, silage quality, forestry growth/assortments, aquaculture, energy and industry. More than game mechanics; calibrate reference models and model uncertainty, integrate rather than duplicate mods. Link strategic/tactical/operational planning across multiple time scales. No real feed prescription or agronomic recommendations based on game.
2. **Geospatial and scheduling:** map construction and localization, robust polygon offset, routing/coverage, large maps, continuous conflict, geometry cache invalidation, temporal resources and uncertainty; code and algorithm benchmark. Real-world geodata interoperability and units.
3. **AI:** small CPU estimators, uncertainty, context shift, active learning from players, optional LLM/tool selection, semantic knowledge and explanation. Benchmarks on specific CPU, hard resource budget and validated outputs. No per-vehicle language agents or unbounded online RL.
4. **Code/source audit:** comprehensive pinned repo AST clone and semantic dependency analysis, third-party compatibility, licenses, CI, deterministic builds, profiling; actual source-level dedupe remains unfinished. Research of dependencies instead of reimplementing existing robust crates.
5. **Player/Studio:** UI usability, job market, native wheel support, observer render/OBS feasibility, multiplayer server semantics, portability and install/update. Free access and consent for voluntary community data.
6. **Real-world/global standards:** complete scoped standards and regulatory search by domain, separate safety boundary, research hardware and HIL validation. No real deployment in initial mod. More physics: detailed tire/soil data, hydraulic flow-sharing/load holding, vehicle system identification under varying dt, robust tracking benchmarks, marine/aerial model calibration. Real research requires measured data.

Closure rule inherited from v0.3: two documented broad discovery passes with no new high-priority families, and resolved or explicitly deferred blockers. This targeted phase is not closure. Complete game installation, runtime tests, comprehensive literature/full standards and source-level clone audit remain blocked/incomplete. Actual FS25 performance and cross-domain support remain unverified. Phase IV adds mathematical references, a candidate model register and validation requirements; not a functioning mod.

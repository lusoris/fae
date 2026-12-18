# 21 — Phase III evidence gates and research closure tracking

This extends (not replaces) the v0.2 implementation dependency plan [17](17-implementation-plan.md). All earlier work packages remain. No repository implementation or game runtime was executed this phase; the new artifacts are reference models, documented candidates and contracts.

## Gated deltas

| Work package | Added evidence and exit condition |
|---|---|
| P00 | Source/algorithm family dedupe, search log, selected source links verified; complete source-level AD/CP/forks audit still pending. Establish provenance, permission and license review for code/data use. |
| P01 | Consume `registers/capability-crosswalk.json`. Probe actual game build, base + DLC + mods. Class index and gameplay descriptions are only C1; publish C2–C5 by config. Test read-only inventory, no data mutation, stable identity and attached-chain authority. |
| P02 | Benchmark external bridge as outlined in 18; platform and process boundaries are decisions contingent on measurements. Include clock/pause, malformed/reordered files, stale commands, restart, permissions and acknowledgement loss. |
| P03 | Add native steering assistance and TestRunner packaging checks; not substitutes for functional runtime. Include multiple versions and DLC availability. |
| P04/P05 | Port reference semantics in 20 to Rust/Lua; independent reference tests and bounded trace replay. Prove root/attached-channel conflicts, server permissions and explicit handback. Multi-actor interleavings, asynchronous completion and actual multiplayer needed; keep manual unclaimed operations valid. |
| P07 | Actual physical transfer with source/accepted destination quantities, conversions, types, carrier, evidence and partial failure; no direct stock injection. Run normal and lost-ack/save-reload scenarios. |
| P08/P11 | Extend dispatch oracle with discrete-event queues, transport capacity and manual availability. Model precedence, variable durations, blocked capacity and shared actor resources. Compare simple dispatch, exact tiny oracle and rolling planner under same workloads. Calibrate with observed game timing. |
| P10/P12 | TAMP witnesses for physical manipulation, multimodal cargo, forestry, rail, marine/aquaculture, drones and DLC service jobs; parameterized generic tasks, not duplicated planner/ledger. Expand coverage census rather than freeze list at 131. |
| P13/P14 | Retain realism/AI baseline, integrate verified effects, CPU models as candidates. No shift in priorities from game-first. |
| P15 | Preserve independent spectator and read-only telemetry; renderer feasibility and OBS benchmark still open. |
| P16/P17 | Full runtime test matrix, community compatibility, free access, research simulator and separate real-world constraints remain unchanged. |

## Research search log (targeted, 29 Nov 2026)

Searches used public web search and official GDN links. The rows summarize representative queries (not a systematic database export). Screening depth distinguishes class index, selected methods, and abstract/documentation. Not all returned records reviewed. No literature saturation claim. Earlier phases used separate searches; retain original source register. Future systematic pass: export results from OpenAlex/Crossref, publisher collections and institutional indexes, explicit inclusion/exclusion reason and citation snowballing. Do not count multiple mirrors/versions as separate evidence. Full texts/licenses where necessary.

| Query/family | New/extended evidence | Disposition / remaining gaps |
|---|---|---|
| FS25 LUADOC SpecializationManager, VehicleSystem, FillUnit, FillTrigger, Dischargeable, Enterable, AIDrivable, WorkArea | S96–S105, existing S04/S70 | Selected methods reviewed; reject FS19/22 hits as current API evidence. Runtime role, version and permissions pending. |
| FS25 Shovel, Mountable, ProductionPoint, ProductionChainManager, husbandry, IK, construction, storage, trains and weather | S106–S116 | Selected methods or index only; C1. Full installed discovery and DLC actions pending. |
| Open-RMF fleet adapter traffic schedule negotiation | S117 | Architectural reference, not mandatory ROS runtime. Compare actual implementations and licensing. |
| MRTA taxonomy Gerkey/Mataric, Korsah et al. | S118–S119 | Distinct taxonomy contributions; not separate runtime modules. |
| Temporal networks uncertainty dynamic controllability | S120–S121 | Method class; additional papers on CSTNU and probabilistic networks found but not deeply reviewed; defer advanced formalism until need shown. |
| PDDLStream, integrated symbolic sampling TAMP | S122, existing S41 | Primary method vs survey; compare bounded templates, do not prematurely implement all. |
| AGV deadlock Petri nets manufacturing | S123 | Cross-domain model; evaluate wait-for graphs and model checking. |
| Grain logistics DES, farm scheduling review, heterogeneous multiday dispatch | S124–S127 | Compare research and calibrate; synthetic queue experiment not replication. |
| Flatland rail benchmark | S128 | Primary proceedings link verified; author-hosted PDF duplicate, not additional source. |
| Variable autonomy manipulator review | S129 | Distinct control-sharing/mode-transition axes; complements existing HRI references. |
| Official aquaculture feed/pallet workflow, leisure fishing, emergency DLC, drone battery swap, battery service mod | S130–S133, S84/S86 | Game descriptions; no callable API. Retain physical/manual play. Existing press and product pages grouped, no double-counted independent claims. |

## Next research passes (explicitly open)

1. Full source audit of pinned AD/CP and modern forks: normalized AST/clone detection, call graph, semantic responsibility crosswalk, interface differences, test coverage, actual licenses. Candidate reuse only with tests and compatible licensing. Do not port code merely because it exists. Benchmark existing mods first.
2. Native documentation exhaustive class/symbol census and authorized installed-runtime probe (requires game/asset/DLC access); map placement, motion, port geometry, object identity, recipe and state update semantics. Confirm what cannot be automated legitimately; keep manual/assisted.
3. Physics, calibration and robust control: terrain/tire, mass/load and inertia, hitch articulation, nonlinear reversing, crane IK/stability, boats and drones. Compare exact/reference dynamics and controller timing. Game physics wins for execution; real models inform shadows and optional effects.
4. Whole-farm mathematical planning deepening: agronomic rotation constraints, weather windows, herd/feed, aquaculture, forestry age classes, production recipes, energy, inventory/finance and capacity investment. Link biological/physical clocks; uncertainty and scenario optimization. Further research methods beyond already reviewed papers.
5. Spatial data and optimization benchmarking: geometric robustness, route cache invalidation, map inference, dynamic occupancy, collision/time sweeps, large maps. Compare native AD/CP/forks with identical fixtures; CPU-first without unmeasured performance promises.
6. AI research: small CPU estimators and tool-calling local models versus deterministic baseline, data/model provenance, resource caps, no hidden mutation or policy/authority bypass. Evaluate model necessity rather than requiring LLM.
7. UI/creator: player job board, wheel/pedal experience, localizations, observer renderer, access policy, low-distraction guidance, human satisfaction, cooperative multiplayer. Explore streaming client constraints and legal/licensing requirements.
8. Cross-domain/real world: global standards/safety, headless research backend and domain-specific calibration, maintain independent safety/ODD for real hardware. No automatic physical deployment. All previous research/backlog retained.

Research closure: two documented successive broad discovery passes that yield no new high-priority method or operation family, plus resolved or explicitly deferred evidence blockers. This targeted phase added new families and therefore does not satisfy closure. FS25 installed census, runtime tests and comprehensive source and literature audits remain open. Version 0.3 is an incremental research baseline rather than a finished implementation specification.

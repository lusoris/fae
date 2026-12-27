# Farm Autonomy Engine — research and implementation baseline v0.48

**2026-11-29 | Working title | Architecture and research, not a functioning mod**

## Mission

Build an open, CPU-first autonomy engine for agricultural machinery, material handling, logistics and farm operations. FS25 is the first execution backend and an accessible research laboratory. Design the reusable core for eventual real-world robotics, but never confuse game success with machine safety or field validation. The default direction is as realistic as practical, not an artificial separation into two products. Improve the simulator itself when a meaningful, measurable gap can be closed through legitimate, compatible mod APIs.

## Reading order

1. [Research synthesis and prior art](research/01-prior-art.md) — code audit, scientific baselines, ecosystems and research gaps.
2. [Reality-gap register and agronomy](research/02-reality-gap.md) — accept, adapt, shadow-model, integrate, modify or defer each discrepancy.
3. [Architecture and data flow](design/03-architecture.md) — Rust core, Lua backend, temporal and authority semantics.
4. [Universal capabilities and operations](design/04-capabilities.md) — machinery, implements, materials, infrastructure, entire game scope.
5. [Planning, control and learning](design/05-intelligence.md) — deterministic algorithms, local models, experiments.
6. [Real-world transfer and safety](research/06-real-world.md) — standards scope, ODD, validation, global research.
7. [Creator mode and multiplayer](design/07-creator.md) — observer clients, live directing and replay.
8. [Benchmark and acceptance plan](validation/08-validation.md) — measurable baselines, fault injection, compatibility, reproducibility.
9. [Research backlog and delivery gates](validation/09-roadmap.md) — dependency order and unresolved evidence.
10. [Source register](research/10-sources.md) — stable links, what each source establishes, and limitations.
11. [Capability manifest schema](contracts/capability-manifest.schema.json) and [illustrative manifest](contracts/example-machine.json) — draft interface, not a discovered FS25 vehicle.
12. [Reality-gap machine-readable register](contracts/reality-gaps.json) — initial hypotheses for automated tracking.

## Phase II — consolidated extensions

13. [Scientific review](research/11-scientific-review.md) — competing methods, mathematical contracts and experimental questions.
14. [Canonical ownership and deduplication](design/12-deduplication.md) — architecture-level overlap audit and single owners; supersedes earlier overlapping module proposals.
15. [Platform and coverage census](research/13-platform-and-coverage.md) — API evidence and capability discovery.
16. [Playable farm and human authority](design/14-playable-farm.md) — manual jobs, GPS, shared control, handover, multiplayer.
17. [Whole-farm and extended domains](research/15-whole-farm-and-extended-domains.md) — planning, feed, forestry, industry, drones and aquaculture.
18. [Presets, physical logistics and community](design/16-presets-and-community.md) — versioned realism, free access and modular distribution.
19. [Current implementation plan](validation/17-implementation-plan.md) — prioritized work packages and gates; supersedes earlier delivery order while retaining backlog.
20. [Synthetic dispatch experiment](experiments/README.md) — reproducible small assignment oracle, not an FS25 benchmark.
21. [Operation coverage register](registers/operations.json) — seed families for installed-runtime census, all unverified.

## Scope and status

- All vehicle classes and all automatable game operations are a **coverage objective**, not a claim of universal support. Unknown actions are reported, never silently assumed.
- All core functionality should work offline without a subscription or GPU. A separate native planner is optional for a basic Lua-only fallback; native performance and bridge feasibility are untested.
- Prefer clean, reusable interfaces; no wholesale rewrite until reproducible comparisons show benefit. Existing projects are valuable baselines and possible collaborators.
- Documented facts are cited using source IDs in the register. Proposals and experiment targets are explicitly identified as such. This is an expanded literature and code review, not a systematic review of all publications, standards or mods.
- Full standards text, game installation, exact game build, live engine API probes, hardware and field data were not available for this baseline. No gameplay tests, inference benchmarks or physical deployment were performed.
- Physical movement and human play are mandatory architecture requirements. FAE can observe external game shortcuts but never silently substitute virtual inventory transfers.
- Synthetic dispatch, contract and queueing experiments executed; they are not evidence of in-game improvement.
- License choice for FAE is not decided. Do not import code or proprietary game data without a license and redistribution review.

## Phase III — verified documentary evidence and reference contracts

22. [Runtime API evidence](research/18-runtime-api-evidence.md) — source-level documentation, version gap, evidence ladder, authorized runtime probes and DLC workflow evidence.
23. [Cross-domain operations research](research/19-operational-research.md) — heterogeneous fleet allocation, temporal uncertainty, TAMP, deadlocks, rail and physical logistics.
24. [Operation and authority contracts](design/20-operation-and-authority-contract.md) — physical custody, conversions, partial transfer, human takeover and replay protection; refines canonical modules without duplicating state.
25. [Capability crosswalk](registers/capability-crosswalk.json) — 107 preserved v0.2 operation IDs plus 24 candidate variants/extensions; not 131 verified or distinct canonical operations. C1 candidate and gameplay evidence only; runtime validation pending.
26. [Executable reference tests](experiments/README.md) — bounded authority/transfer model and physical logistics DES, deterministic synthetic scenarios.
27. [Phase III gates and search log](validation/21-phase-III-gates.md) — retains all 18 original work packages; new acceptance criteria, source families and explicit next research priorities.

Phase III adds 38 source entries (S96–S133), retaining prior 95 IDs. A source entry is not necessarily an independent publication or experimental result. All original topics and physical/manual-play requirements remain. No game runtime tests, field experiments or comprehensive AST/code deduplication were performed. The public documentation is v1.20 while the GDN TestRunner targets newer builds; actual runtime evidence is required. No claim of research saturation.

## Phase IV — physical modeling and adaptive machine control

28. [Machine physics and dynamics](research/22-physics-and-dynamics.md) — native API semantics, configuration geometry, tire/soil, duty cycle, manipulation, rail, marine and aerial models; tiered fidelity, physical effect conflicts.
29. [Adaptive machine contract](design/23-adaptive-machine-contract.md) — structural signatures, observations, validated learning lifecycle, bounded controller selection and player authority.
30. [Motion candidate register](registers/motion-models.json) — nine model families, seven effect-conflict families; candidate evidence only.
31. [Phase IV gates](validation/24-phase-IV-gates.md) — runtime matrix, dedupe decisions, source screening log and remaining research.
32. [Motion oracle](experiments/motion_oracle.py) and [results](experiments/motion-results.json) — synthetic calibration, ideal articulated chain and stopping screen; no game-performance claims.

Phase IV adds 39 source entries (S134–S172), retaining 133 previous IDs, and seven reality-gap entries. The original 131 operation candidates remain unverified. All 18 canonical module boundaries retained; source-level clone audit remains pending. Runtime measurement and exhaustive literature search remain open. The game-first physical operation, human play, free distribution, whole-farm and non-farming coverage, Studio and separate real-world research requirements remain unchanged. New reference models are not physical-machine operating advice or production controllers.

## Phase V — agronomy, biological resources and whole-system economics

33. [Agronomy and bioeconomics review](research/25-agronomy-and-bioeconomics.md) — crop/soil water, rotations, nutrients, animals/feed, forestry, aquaculture, production, storage quality and economics.
34. [Domain-provider contract](design/26-domain-provider-contract.md) — separates observations, forecasts and actual effects; shared planner and hierarchical decisions, physical logistics, human authority and presets.
35. [Domain/effect register](registers/domain-providers.json) — 15 provider families and nine possible effect overlaps; no verified implementation.
36. [Phase V validation and research log](validation/27-phase-V-gates.md) — game-first gates, scientific comparisons, outstanding biology and planning gaps.
37. [Farm planning oracle](experiments/farm_plan_oracle.py) and [results](experiments/farm-plan-results.json) — exact synthetic two-season enumeration, Pareto alternatives, physical trip/storage constraints, mass and shared-capacity tests.

Phase V adds 34 source entries (S173–S206), retaining 172 earlier entries, and eight reality-gap entries (29 cumulative). Some new entries complement earlier source families; source count is not a paper count. All 18 canonical module boundaries and 131 operation candidates retained. Five experiment scripts; actual FS25 runtime access, model calibration, full source-level dedupe, licensing and comprehensive literature coverage remain open. No animal, environmental, farm management or economic real-world recommendations derived from synthetic inputs. No claim of research saturation. Next major phase: geospatial intelligence and advanced routing.

## Phase VI — geospatial intelligence and advanced navigation

38. [Geospatial and routing research](research/28-geospatial-and-routing.md) — automatic map discovery, topology changes, semantic corridors, robust geometry, advanced routing, coverage, traffic and multimodal operations.
39. [Spatial and route contract](design/29-spatial-and-route-contract.md) — frames, observations, revision lineage, route and reservation receipts, coverage and physical transitions.
40. [Navigation candidate register](registers/navigation-models.json) — ten algorithm/model families, canonical owners and validation gates.
41. [Phase VI gates and research log](validation/30-phase-VI-gates.md) — twelve validation gates, source screening and next-phase priorities.
42. [Navigation oracle](experiments/navigation_oracle.py) and [results](experiments/navigation-results.json) — 480 turn-aware graph comparisons, nine grid searches, cache and continuous collision counterexamples.

Phase VI adds 30 source entries (S207–S236), preserving all previous IDs, and seven reality gaps (36 total). Source entries are not independent paper counts. All 18 canonical module boundaries and 131 operation candidates retained. Six experiment scripts; all new synthetic tests pass. No game-runtime experiments, dataset acquisition, actual Fields2Benchmark runs, source clone audit or full scientific literature/standards screening. Next major phase: CPU-first AI and specialized learning, followed by player experience/Studio, code/dependency deduplication, global interoperability and the final integrated implementation plan.

## Phase VII — CPU-first intelligence, uncertainty and learning from players

43. [CPU intelligence research](research/31-cpu-intelligence.md) — predictor baselines, uncertainty and shift, player demonstrations, specialized local models, tool reasoning, CPU co-load and privacy.
44. [Intelligence contract](design/32-intelligence-contract.md) — typed forecasts, learning lifecycle, template approval, proposal-only assistant and bounded inference.
45. [Intelligence model register](registers/intelligence-models.json) — ten model families, sources, owners, evaluation gates.
46. [Phase VII validation and search log](validation/33-phase-VII-gates.md) — 13 gates, synthetic experiment interpretation, unresolved research.
47. [Intelligence oracle](experiments/intelligence_oracle.py) and [results](experiments/intelligence-results.json) — episode-grouped prediction/calibration and hidden-shift negative control, proposal scope/revision reference tests.

Phase VII adds 33 source entries (S237–269), preserving previous IDs, and four reality gaps (40 total). All 18 canonical module boundaries, 131 operation candidates and prior research retained. Seven executable experiment scripts. No actual game-runtime telemetry, trained or downloaded language model, real inference measurements, full source-level clone audit or exhaustive literature/standards review; no safety claim. Optional learning is a shared resource and never required for manual or autonomous operation. Next phase: player experience, multiplayer, GPS and Studio, then source/dependency deduplication, global interoperability and final specification.


## Phase VIII — player experience, multiplayer and Studio

48. [Player/multiplayer/Studio research](research/34-player-multiplayer-studio.md) — native input and ownership, shared control, GPS and job boards, camera/render tiers, privacy, OBS, replay and human factors.
49. [Player and Studio contracts](design/35-player-studio-contract.md) — scoped projections, per-channel ownership, camera and media contracts, canonical deduplication.
50. [Player and Studio candidate register](registers/player-studio-models.json) — nine families, owners, sources and gates.
51. [Phase VIII validation and search log](validation/36-phase-VIII-gates.md) — 14 gates, runtime matrix, scientific and platform comparisons, outstanding research.
52. [Studio oracle](experiments/studio_oracle.py) and [results](experiments/studio-results.json) — synthetic scoped projection fault tests and causal camera-selection tradeoffs.

Phase VIII adds 32 source entries (S270–S301) and five reality gaps (45 total). All 18 canonical modules and 131 operation candidates remain. Eight executable experiment scripts. Source entries are not distinct papers; this is targeted research, not a systematic review. No game runtime, actual multiplayer, controller hardware, OBS, camera/render or viewer tests. Mod source/licensing and actual client/server licensing still need review; independent observer is conditional, same-client multiple outputs experimental. No performance/security/real-world safety claims from toy models. Next: source-level and dependency audit, global standards/interoperability, final consolidated implementation specification.


## Phase IX — source-level deduplication and dependency engineering

53. [Source and dependency audit](research/37-source-and-dependency-audit.md) — 11 pinned trees, exact blob and fork comparison, selected source review, two token-shingle probes, license risks and full audit protocol.
54. [Reuse and build boundaries](design/38-reuse-and-boundaries.md) — 20 provisional dispositions, dependency gates and compatibility/migration design.
55. [Source audit receipt](registers/source-audit.json) — immutable snapshot and selected blob evidence, raw comparison counts.
56. [Reuse decision register](registers/reuse-decisions.json) — ownership and 16 dependency candidates; none selected for production.
57. [Phase IX gates](validation/39-phase-IX-gates.md) — explicit pending corpus, runtime, license and build work.
58. [Reproducible audit tool](tooling/source_audit.py) — local tree and shingle comparisons and self-test; [results](experiments/source-audit-results.json).

Phase IX adds 25 source entries (S302–S326); prior sources and experiments retained. 18 canonical modules and 131 operation candidates unchanged. Partial source-level audit with 11 pinned trees, 33 selected file receipts and two shingle comparisons; no whole-repository AST scan. No actual dependencies selected, source imported, game/runtime profiling or crate build. Direct clone unavailable in container; full-corpus acquisition and licensing remain gates. No research saturation claim. Next phase: global standards and real-world interoperability, then final implementation consolidation.


## Phase X — standards, interoperability and renewed discovery

59. [Standards and interoperability](research/40-standards-and-interoperability.md) — international scope, agricultural and adjacent machines, standards-based data interchange and real-world transfer limits.
60. [Interoperability and policy contract](design/41-interoperability-and-policy-contract.md) — proposed typed semantics, independent backend authority, evidence scopes and provisional ownership refinements.
61. [Phase X gates](validation/42-phase-X-gates.md) — standards and evidence prerequisites; hardware execution excluded.
62. [Research completeness challenge](research/43-research-completeness.md) — review of accumulated coverage, new evidence, 36-track frontier, explicit discovery/closure rules.
63. [Machine-readable research frontier](registers/research-frontier.json) — 36 research tracks, priority, status, next research and closure artifact; new source records.

Phase X extends the source register with S327–S378 (52 standards/interoperability entries) and S379–S407 (29 targeted gap-discovery entries). All previous topics and 131 candidate operations retained, all operations remain unverified in game. Existing 18 module boundaries and reuse decisions are **provisional** and must be revisited after discovery and evidence appraisal. The next phase is expanded research, not final deduplication. No exhaustive literature, installed asset or code census; no game execution, actual dependency builds or hardware validation. See the new research frontier. Retain previous experiments; the policy contract oracle is an abstract test only.


## Phase XI — construction, earthworks, mining and surveying

64. [Construction and earthworks research](research/44-construction-earthworks-and-surveying.md) — TerraFarm source and license, survey frames, grade/quantity geometry, dry mass, excavator physics, mining dispatch and native construction.
65. [Terrain and construction contract](design/45-terrain-and-construction-contract.md) — versioned surveys and designs, custody, provider authority and observed completion.
66. [Earthwork model register](registers/earthwork-models.json) and [source index](registers/earthwork-sources.json) — 12 candidate families, 10 selected source receipts, 39 new source entries.
67. [Phase XI gates](validation/46-phase-XI-gates.md) — 15 gates, runtime/field evidence and search expansion.
68. [Earthwork oracle](experiments/earthwork_oracle.py) and [results](experiments/earthwork-results.json) — 250 seeded exact allocation comparisons and finite grade choices, volume-state and survey bounds.

Phase XI adds S408–S446 (39 source entries), 16 operation candidates and seven reality gaps; G07 moves from shallow to substantial initial screen, not closure. The full prior package is retained with updated cumulative registers and manifest. TerraFarm's pinned CC BY-NC-ND license requires clarification; no code imported. All runtime, field, legal and full-text literature/standards validation remain pending. Final deduplication remains deferred, 18 module boundaries provisional. Next: G08 farmstead and infrastructure/facility design; water, energy and maintenance follow.


## Phase XII — infrastructure, facilities and renewed game discovery

69. [Infrastructure and map authoring research](research/47-infrastructure-and-map-authoring.md) — site layout, roads, capacity, life cycle, live world editing and offline map creation.
70. [Facility and map contract](design/48-facility-and-map-contract.md) — design previews, approval, versioned changes and export.
71. [Phase XII gates](validation/49-phase-XII-gates.md) — 15 gates; final deduplication deferred.
72. [Gameplay discovery](research/50-gameplay-discovery.md) — documented API category census and neglected game systems.
73. [Facility models](registers/facility-models.json), [gameplay discovery register](registers/gameplay-discovery.json), [source index](registers/facility-sources.json).
74. [Facility oracle](experiments/facility_oracle.py) and [results](experiments/facility-results.json).

Phase XII adds 35 source entries (S447–S481), 13 operation candidates (160 cumulative) and six reality gaps (58 cumulative). 52 script, 33 engine category labels and 25 feature candidates are documented, not an installed census. Site planning, physical construction, permission-scoped live edits and separate offline map authoring are distinct. G08 initial substantive research; all prior evidence and tracks retained. No game runtime, Editor, dependency builds, full papers/standards or physical site validation. Final module/dependency deduplication remains deferred. Next: G10/G11 water and energy, alongside continued gameplay coverage discovery.

## Phase XIII — water, hydraulics and energy engineering

75. [Water, hydraulics and energy research](research/51-water-hydraulics-energy.md) — installed game semantics, hose networks, rain, irrigation, drainage, slurry, electrification, gas and heat.
76. [Utility-network contract](design/52-utility-network-contract.md) — typed ports, verified physical flow, native abstract services, power/energy and carrier accounting.
77. [Utility model register](registers/utility-models.json) and [source index](registers/utilities-sources.json) — 15 model families, eight potential effect conflicts, 47 additional entries.
78. [Phase XIII validation gates](validation/53-phase-XIII-gates.md) — 18 proposed gates and open evidence.
79. [Utilities oracle](experiments/utilities_oracle.py) and [results](experiments/utilities-results.json) — synthetic integrated dispatch and hydraulic residual/analytic tests.

Phase XIII adds S482–S528 (47 new source entries), 18 operation candidates (178 cumulative), 12 reality gaps (70 cumulative), 10 gameplay feature candidates and an executable reference test. G10/G11 substantial initial research, not closure. Prior topics retained; source register entries are not necessarily independent evidence. No FS25 execution, DLC source review, dependency builds, full standards, real hardware or comprehensive literature. No real-world utility design or safety claims. Final deduplication deferred; next G09 maintenance/reliability/asset lifecycle, then industrial production and other frontier tracks.

## Phase XIV — maintenance, reliability, recovery and assets

80. [Maintenance research](research/54-maintenance-reliability-and-assets.md) — source-level ADS/EVM/VDT, native condition, prognosis, workshop, parts, recovery, lifecycle and bifacial PV follow-up.
81. [Maintenance and asset contract](design/55-maintenance-and-asset-contract.md) — provider authority, asset identity, typed service intent and receipts, actual physical recovery and human participation.
82. [Maintenance model register](registers/maintenance-models.json) and [source receipts](registers/maintenance-sources.json).
83. [Phase XIV gates](validation/56-phase-XIV-gates.md) — 18 gates and follow-on search ledger.
84. [Maintenance oracle](experiments/maintenance_oracle.py) and [results](experiments/maintenance-results.json).

Phase XIV adds S529–S562 (34 new source entries), 16 operation candidates (194 cumulative), eight reality gaps (78 cumulative), seven gameplay entries (42 cumulative), seven file-level receipts and an executable stochastic reference (13 experiments total). G09 substantial initial screen, not closure. Previous artifacts retained; updated cumulative registers. No actual FS25, real machinery or systematic literature validation; ADS GPL and EVM explicit redistribution restrictions require licensing review. User's bifacial agrivoltaics addition retained; shade geometry and crop response still need modeling. No final architecture/deduplication freeze. Next G20 industrial production, warehousing and material handling; other frontier tracks retained.


## Phase XV — industrial production and playable real-farm twins

85. [Industrial research](research/57-industrial-production-and-handling.md) — physical handling, production, warehouse and intermodal logistics; native semantics and pinned Production Revamp audit.
86. [Industrial and custody contract](design/58-industrial-and-custody-contract.md) — typed lots, storage, shared capacity, transformations, staged handling and player authority.
87. [Bidirectional digital twin](research/59-bidirectional-farm-twin.md) — real farm → playable FS scenario → independently validated recommendations, immutable observed state, privacy and calibration. No real control.
88. [Industry model register](registers/industry-models.json), [source receipts](registers/industry-sources.json).
89. [Phase XV gates](validation/60-phase-XV-gates.md) — 21 initial gates; further research.
90. [Industry oracle](experiments/industry_oracle.py) and [results](experiments/industry-results.json).

Phase XV adds 49 source entries (S563–S611), 18 operation candidates (212 cumulative), nine reality gaps (87 cumulative), eight gameplay entries (50 cumulative), seven source-file receipts and one executable reference. All earlier topics retained. G20 substantial initial screen; G37 new partial long-term track, not a hard steer or MVP prerequisite. No actual FS25 runtime, full literature screening, actual real farm import, forecast validation, hardware control or final architecture/deduplication. Next: specialty agriculture and environmental engineering.


## Phase XVI — specialty agriculture and environmental engineering

91. [Specialty agriculture and environment](research/61-specialty-agriculture-and-environment.md) — native Precision Farming, orchards, plantations, scouting, IPM, greenhouse climate, biodiversity, erosion and environmental accounting.
92. [Specialty and ecology contract](design/62-specialty-and-ecology-contract.md) — representation, row geometry, evidence, control and effect ownership.
93. [Specialty model register](registers/specialty-models.json), [source index](registers/specialty-sources.json).
94. [Phase XVI gates](validation/63-phase-XVI-gates.md) — 23 proposed validation gates.
95. [Specialty oracle](experiments/specialty_oracle.py) and [results](experiments/specialty-results.json).

Phase XVI adds 39 source entries (S612–S650), 24 operation candidates (236 cumulative), ten reality gaps (97 cumulative), ten gameplay entries (60 cumulative), and one executable reference. G15/G16/G22 substantial initial screens; remaining research and closure evidence pending. All previous files retained, updated registers. No FS25 runtime, actual sensor/model data acquisition, crop treatment, field trials or real forecasts. No final deduplication or fixed architecture. Next: economics, contracting and commercial operations, with forestry/aquaculture and neglected gameplay still open.

## Phase XVII — economics, contracting and commercial operations

96. [Economics, contracts and commerce](research/64-economics-contracts-and-commerce.md) — operational cost, markets, cash timing, contracts, financing, ownership and playable business workflows.
97. [Commercial and settlement contract](design/65-commercial-and-settlement-contract.md) — scoped approvals, obligations vs jobs, quotes, receipts and unknown-outcome recovery.
98. [Commerce model register](registers/commerce-models.json), [source index](registers/commerce-sources.json) — 14 model families, nine possible effect conflict families.
99. [Phase XVII gates](validation/66-phase-XVII-gates.md) — 20 proposed validation gates.
100. [Commerce oracle](experiments/commerce_oracle.py) and [results](experiments/commerce-results.json) — finite scenario and settlement envelope, independent enumeration.

Phase XVII adds 36 source entries (S651–S686; two exact previously registered URLs reused), 22 operation candidates (258 cumulative), ten reality gaps (107 cumulative), nine gameplay entries (69 cumulative) and one executable reference (16 total). G12/G13 substantive initial screening, G26 partial. Previous source IDs and files retained; cumulative registers and manifest updated. No actual FS25 runtime, real-farm data ingestion, real financial action, comprehensive scientific/standards review or final dependency selection. Source entries are not independent papers or supported features. Next G18 forestry and timber logistics, then G19 aquaculture/marine/offshore and G21 municipal/other underexplored gameplay. Final deduplication remains deferred.


## Phase XVIII — forestry, cross-project reuse and biomimetics

101. [Forestry and timber supply chain](research/67-forestry-and-timber.md), [forestry contract](design/68-forestry-contract.md), [forestry models](registers/forestry-models.json), [forestry sources](registers/forestry-sources.json).
102. [Cross-project reuse](research/69-cross-project-reuse.md), [60-repository inventory and file evidence](registers/fleet-reuse-audit.json), [bounded controller intake](registers/controller-reuse-intake.json). No GitHub changes, full clone audit or controller submission.
103. [Biomimetics cross-domain research](research/70-biomimetics-cross-domain.md), [mechanism and null-model register](registers/biomimetics-mechanisms.json), [source index](registers/biomimetics-sources.json).
104. [Phase XVIII gates](validation/71-phase-XVIII-gates.md), [forestry reference](experiments/forestry_oracle.py), [results](experiments/forestry-results.json), [biomimetic comparison](experiments/biomimetic_dispatch.py), [results](experiments/biomimetic-dispatch-results.json).

Adds 36 source entries (S687–S722; separate GitHub file receipts), 20 operation candidates (278 total), 10 reality gaps (117 total), eight gameplay entries (77 total), two executed synthetic references (18 total), two new cross-cutting tracks (39 total). Forestry initial substantial screen; cross-project and biomimetic tracks partial. User additions do not redirect FS25-first scope. No full standards/systematic appraisal, runtime FS25, real hardware or game benefit claims. Prior files retained, cumulative registers extended, README stale heading corrected. Next dedicated pass G19 aquaculture/marine/offshore, followed by neglected gameplay. No final deduplication or dependency freeze.


## Phase XIX — aquaculture, marine and offshore operations

105. [Aquaculture and marine research](research/72-aquaculture-marine-and-offshore.md) — native and modded fish workflows, cohort and nutrient models, RAS, aquatic life support, navigation, harbor, vessel service, biomimetic sensing and standards.
106. [Aquaculture and marine contract](design/73-aquaculture-and-marine-contract.md) — typed habitats/cohorts, marine capability and intermodal custody, authority, provider effects.
107. [Aquaculture models](registers/aquaculture-models.json), [source index](registers/aquaculture-sources.json).
108. [Phase XIX gates](validation/74-phase-XIX-gates.md), [reference oracle](experiments/aquaculture_oracle.py), [results](experiments/aquaculture-results.json).

Adds 32 source entries (S723–S754), 22 operation candidates (300 cumulative crosswalk rows; 107 original seed operations unchanged), 11 reality gaps (128 cumulative), seven gameplay entries (84 cumulative), three biomimetic candidates (19 total) and one executable reference (19 total). G19 initial substantial screen; G38/G39 retained. No actual FS25 execution, validated species thresholds, multi-vessel service scheduling, hardware, complete literature/standards or license/build validation. No final deduplication or architecture freeze. Next: G21 municipal/winter/landscaping/emergency and G35 neglected gameplay.


## Phase XX — municipal services and protected play

109. [Municipal/winter/public-services research](research/75-municipal-winter-and-public-services.md) — snow, road arc service, landscaping, infrastructure, simulated emergency roles and intentional leisure.
110. [Municipal service and play contract](design/76-municipal-service-and-play-contract.md) — transit vs service, provider effect ownership, authority, safe game handover, protected player activity.
111. [Municipal models](registers/municipal-models.json), [source index](registers/municipal-sources.json).
112. [Phase XX gates](validation/77-phase-XX-gates.md), [arc reference](experiments/municipal_oracle.py), [results](experiments/municipal-results.json).

Adds S755–S789 (35 source entries), 22 candidate operations (322 cumulative), 11 reality gaps (139 cumulative), 12 gameplay entries (96 cumulative), one biomimetic family (20 total), one executable reference (20 total). G21 initial substantial screen; G35 partial, all 39 tracks retained. No installed DLC/mod API, full-text systematic appraisal, public-road validation, actual CARP benchmark corpus, dependency builds or real emergency operations. No architecture freeze or final deduplication. Next dedicated work G25/G26/G27 human factors, accessibility, multiplayer and Studio; actual P0 runtime census remains unresolved.


## Phase XXI — human factors, accessibility and cooperative control

113. [Human factors and cooperative control](research/78-cooperative-control-and-human-factors.md) — new input/accessibility mods, per-channel delegation, multiplayer/save reconciliation, optional Studio and player study design.
114. [Cooperative control refinement](design/79-cooperative-control-refinement.md) — device sessions, native before-write authority, explicit handback, scoped read-side and no unwanted play.
115. [Model register](registers/cooperative-models.json), [source index](registers/cooperative-sources.json).
116. [Phase XXI gates](validation/80-phase-XXI-gates.md), [handover oracle](experiments/handover_oracle.py), [results](experiments/handover-results.json).

Adds S790–S810 (21 sources; 36 previously registered entries referenced), 18 operation candidates (340 cumulative), 10 reality gaps (149 cumulative), eight gameplay discoveries (104 cumulative) and one executable reference (21 total). G25/G26/G27 initial substantial screen; all 39 tracks and prior paths retained; no new mandatory dependencies or biomimetic family. G38 and G39 remain partial. No actual FS25 runtime, mod source/license audit, human/device/renderer/multiplayer tests or physical validation. Next G05 implement manipulation and work quality; G01–03/G38 P0 remain open, subsequent research and final deduplication deferred.


## Phase XXII — universal implement manipulation and work quality

117. [Implement research](research/81-implement-manipulation-and-work-quality.md) — native code, mod semantics, geometry, hydraulics, contact, measured effects and biomimetics.
118. [Manipulation and quality refinement](design/82-manipulation-and-quality-refinement.md) — typed topology, service state, motion and evidence, existing canonical owners.
119. [Model register](registers/manipulation-models.json), [source index](registers/manipulation-sources.json).
120. [Gates](validation/83-phase-XXII-gates.md), [oracle](experiments/manipulation_oracle.py), [results](experiments/manipulation-results.json).

Adds S811–S834 (24 entries), 22 operation candidates (362 total), 11 reality gaps (160 total), 8 gameplay discoveries (112 total), one executable reference (22 total). G05 initial substantial screen; G38/G39 retained, B08 expanded without duplicate family. No runtime tests, full standard review, hardware or full collision validation. No final architecture/deduplication freeze or controller submissions. Next G28/G29/G36 evidence/benchmark infrastructure, headless simulation and clock semantics.


## Phase XXIII — headless simulation, reproducibility and long-duration time

121. [Research](research/84-headless-simulation-and-reproducibility.md), [simulation and evidence contract](design/85-simulation-clock-and-evidence-contract.md).
122. [Model register](registers/simulation-models.json), [source index](registers/simulation-sources.json), [experiment evidence inventory](registers/experiment-evidence-inventory.json).
123. [Gates](validation/86-phase-XXIII-gates.md), [reference](experiments/simulation_oracle.py), [results](experiments/simulation-results.json).

Adds S835–S852 (18 entries), 10 operation candidates (372 total), 10 reality gaps (170 total), six gameplay discoveries (118 total), one executable reference (23 total). G28/G29/G36 initial substantial screen; G38/G39 retained. Prior paths preserved. Earlier experiments not rerun. No runtime, native headless acceleration, FMU integration, real model validation, actual performance measurements or controller submissions. Next G30/G34 interoperability, security and operational trust; no final deduplication.


## Phase XXIV — interoperability and operational trust

124. [Research](research/87-interoperability-and-operational-trust.md), [interchange and trust refinement](design/88-interchange-and-trust-refinement.md).
125. [Model register](registers/trust-models.json), [source index](registers/trust-sources.json).
126. [Gates](validation/89-phase-XXIV-gates.md), [reference](experiments/trust_oracle.py), [results](experiments/trust-results.json).

Adds S853–S868 (16 entries), six supporting operation candidates (378 total), eight reality gaps (178 total), one executable reference (24 total). Gameplay discovery count unchanged (118): this is cross-cutting evidence, not newly verified gameplay. G34 substantial initial screening, G30 remains partial pending normative texts and applicable regional review. G38/G39 retained; no mandatory dependencies, runtime/native tests, live data integrations, compliance or controller submissions. Next G31/G38 software and dependency lifecycle and reuse qualification, followed by community/release and remaining frontier. No architecture freeze.


## Phase XXV — dependency lifecycle and cross-repository qualification

127. [Research](research/90-dependency-lifecycle-and-fleet-qualification.md), [dependency/evidence refinement](design/91-dependency-and-evidence-lifecycle-refinement.md).
128. [Pinned fleet qualification](registers/fleet-qualification.json), [method sources](registers/lifecycle-sources.json), updated [bounded controller intake](registers/controller-reuse-intake.json).
129. [Gates](validation/92-phase-XXV-gates.md), [reference](experiments/dependency_lifecycle_oracle.py), [results](experiments/dependency-lifecycle-results.json).

Adds S869–S881 (13 source entries, one existing URL reused), 30 selected pinned GitHub read receipts including prior file rereads, 10 repositories and 12 commit revisions including two consumed pins, nine observed dependency edges, 17 component dispositions, one executed reference (25 total). 60 unique public repositories refreshed; missing private/local repositories, full semantic clone analysis, real toolchain builds, full dependency/license closure and actual performance remain open. G31 substantial initial screening; G38 partial. No new operation, gameplay, reality-gap or biomimetic family rows, no dependencies admitted, no new controller tasks or external writes. Next G32/G33 community/content authoring, release and regression strategy. Final deduplication deferred.


## Phase XXVI — community ecosystem, SDK and sustainable release

130. [Community SDK and release research](research/93-community-sdk-and-release-strategy.md) — official platform boundary, content contribution, interoperability, free distribution, onboarding and support, combinatorial regression.
131. [Community adapter and release contract](design/94-community-adapter-and-release-contract.md) — evidence envelope, migration, recovery and compatibility.
132. [Community models](registers/community-models.json), [source index](registers/community-sources.json).
133. [Phase XXVI gates](validation/95-phase-XXVI-gates.md), [regression oracle](experiments/community_regression_oracle.py), [results and actual selected fixture rows](experiments/community-regression-results.json).

Adds 13 source entries S882–S894 (S92,S96,S470 reused), 12 candidate model families, 23 proposed gates and one executed reference (26 total). 648 Cartesian configurations, 420 feasible synthetic configurations; 13 pairwise rows cover all 135 feasible pairs, 37 three-way rows cover all 547 feasible triples. Pairwise omits 190 feasible triples; one targeted mandatory witness included while retaining pair coverage. No claim of minimum suite or real test/CI cost. G32/G33 substantial initial screens; G01–G03,G30,G35,G37–G39 partial. No new operation, reality-gap, gameplay or biomimetic rows, no admitted dependency, runtime, community trial, official distribution, licensing or GitHub/controller changes. Next dedicated pass G37 deeper bidirectional playable farm/site twin, then G39 and G35, with P0 installed/runtime evidence unresolved. Final deduplication deferred.


## Phase XXVII — bidirectional playable farm/site twins

134. [Twin calibration and scenarios](research/96-playable-twin-calibration-and-scenarios.md), [property twin refinement](design/97-property-twin-and-scenario-refinement.md).
135. [Twin model register](registers/twin-models.json), [source index](registers/twin-sources.json).
136. [Phase XXVII gates](validation/98-phase-XXVII-gates.md), [reference oracle](experiments/twin_oracle.py), [results](experiments/twin-results.json).

Adds S895–S904 (10 new sources, 13 reused), 12 provisional model families, 23 gates, one executed synthetic reference (27 total). 400 fit comparisons, 500 CRPS comparisons, 80 held-out artificial observations (60/60 same regime in frozen training residual band, 0/20 shifted), 2,916 two-field reconciliation cases, 128 abstract approval cases; results reproduced byte-for-byte. G37 substantial initial screen only; no real farm, actual GIS, editor/game execution, calibrated probability intervals, field validation or qualified integrations. No new operation, reality-gap ID, gameplay or biomimetic rows; RG86/RG87 refined. All previous paths retained. No new mandatory dependency, controller submission or architecture freeze. Next G39 deep biomimetics and scientific transfer, then G35 remaining gameplay; P0 G01–G03 and G30/G38 still open. Final deduplication deferred.


## Phase XXVIII — deep biomimetics and scientific transfer

137. [Deep biomimetics research](research/99-deep-biomimetics-and-transfer.md), [transfer contract refinement](design/100-biomimetic-transfer-contract.md).
138. [Targeted source screen](registers/biomimetic-transfer-sources.json), [updated mechanism register](registers/biomimetics-mechanisms.json), [cross-project ownership](registers/biomimetic-transfer-ownership.json).
139. [Phase XXVIII gates](validation/101-phase-XXVIII-gates.md), [reference oracle](experiments/biomimetic_transfer_oracle.py), [results](experiments/biomimetic-transfer-results.json).

Adds 18 new source entries, updates all 20 mechanism families and routes 25 gates; one new executed synthetic reference (28 total). 120 graphs, 61,440 subset comparisons, 0 disagreements. 102 feasible, 18 infeasible, reinforcement improves conventional pruning 11, ties 88, worsens 3; no production selection or matched compute-cost claim. Three GitHub default-branch blob receipts (not commit-pinned); existing 20 Watts candidates and Rhizomorph ownership preserved. G39 substantial initial screen; no new operation, reality-gap or gameplay rows; no dependencies, controller submissions, real measurements, runtime validation, or freeze. Next G35 remaining gameplay and player choice. G01–G03, G30 and G38 remain partial.


## Phase XXIX — remaining gameplay, player choice and roleplay

140. [Remaining gameplay research](research/102-remaining-gameplay-and-player-choice.md), [activity intent refinement](design/103-player-choice-and-activity-contract.md).
141. [Play-choice model register](registers/play-choice-models.json), [source index](registers/play-choice-sources.json).
142. [Gates](validation/104-phase-XXIX-gates.md), [reference oracle](experiments/play_choice_oracle.py), [results](experiments/play-choice-results.json).

Adds S923–S938 (16 new entries, six reused), 16 operation candidates (394), eight reality gaps (186), 16 gameplay discoveries (134), 12 model families and 23 gates; one executed synthetic reference (29 total). 240 schedule comparisons, 120 disclosure comparisons, zero disagreements; baseline proposes invalid assignments in 202 fixtures; protected-auto proposals under choice model zero. All previous file paths retained. G35 substantial initial screening; G01–G03, G30, G38 remain partial. No new mandatory dependencies, runtime tests, physical validation, user study or controller submissions. Next G01 installed-content census and acquisition contract; G02/G03 runtime and conflict evidence, G30 and G38 remain. No final deduplication or architecture freeze.


## Phase XXX — installed-content census and capability discovery

143. [Research](research/105-installed-content-and-capability-census.md), [census identity and coverage contract](design/106-installed-census-and-identity-contract.md).
144. [Census model register](registers/census-models.json), [sources](registers/census-sources.json), [local read-only static descriptor acquisition prototype](tooling/installed_census.py).
145. [Gates](validation/107-phase-XXX-gates.md), [reference](experiments/census_oracle.py), [results](experiments/census-results.json).

Adds S939–S947 (9 new source entries, four reused), 12 model families, 20 gates, one executed reference (30 total) and one local research helper. 14 package fixtures (2 read/12 refused or opaque), 600 index lookups (480 stale-index errors), 300 coverage fixtures (8,122 pairs, 278 tested-only inflation); identical result bytes twice. No actual installed content or native tests; G01 stays partial/P0. No new operation, gameplay, reality gap or biomimetic rows. No mandatory dependencies, GitHub changes or controller submissions. Next G02 runtime bridge/probe and execution budgets; then G03, G30, G38. Final deduplication deferred.


## Phase XXXI — runtime bridge and execution budgets

146. [Research](research/108-runtime-bridge-and-execution-budgets.md), [transport and budget refinement](design/109-runtime-budget-and-transport-contract.md).
147. [Models](registers/runtime-bridge-models.json), [source index](registers/runtime-bridge-sources.json), [gates](validation/110-phase-XXXI-gates.md).
148. [Synthetic reference](experiments/runtime_bridge_oracle.py), [results](experiments/runtime-bridge-results.json), [local host-only probe](tooling/file_bridge_probe.py), [observational timing](experiments/file-bridge-host-observation.json).

Adds S948–S957 (10 new sources, five reused), 11 candidate model families and 20 open gates; one deterministic reference (31 total), one separate host-only IPC timing observation. 14,400 queue ticks and 163,840 abstract delta transitions, zero mismatches; 644 local Python file round trips, no digest mismatch. G02 remains partial/P0; actual FS25, Rust, platform, concurrency, durability and performance gates open. No new operation, reality-gap, gameplay or biomimetic IDs; no new mandatory dependencies, GitHub writes or controller submissions. Next G03 whole-mod compatibility and effect ownership, then G30 and G38. Final deduplication deferred.


## Phase XXXII — whole-mod compatibility and effect ownership

149. [Research](research/111-whole-mod-compatibility-and-effect-ownership.md), [effect ownership refinement](design/112-effect-ownership-and-compatibility-refinement.md).
150. [Model register](registers/effect-ownership-models.json), [source index](registers/effect-ownership-sources.json), [gates](validation/113-phase-XXXII-gates.md).
151. [Synthetic reference](experiments/effect_ownership_oracle.py), [results](experiments/effect-ownership-results.json).

Adds S958–S963 (six new sources, nine reused), 12 candidate model families, 22 open gates, one executed synthetic reference (32 total). 15,360 scoped admissions, 2,344 hook-only false admissions, 1,920 random operation requests (81 eligible, all lost under global disable baseline), 3,840 change checks, 126 arithmetic order checks and 72 abstract restore cases, zero disagreements. Identical results twice. G03 stays partial/P0; actual native/effective content, complete source/effect graph, runtime, composition, enforcement and migration gates remain open. No new operations, gameplay, reality gaps or biomimetic families, no mandatory dependencies, GitHub changes or controller submissions. Next G30 international standards and legal requirements, then G38 remaining qualification. Final deduplication deferred.


## Phase XXXIII — international standards and applicability

152. [International research](research/114-international-standards-and-applicability.md), [scope and evidence refinement](design/115-standards-scope-and-evidence-refinement.md).
153. [Source index](registers/international-standards-sources.json), [regional and technical-family register](registers/international-standards-applicability.json), [gates](validation/116-phase-XXXIII-gates.md).
154. [Synthetic reference](experiments/standards_scope_oracle.py), [results](experiments/standards-scope-results.json).

Adds S964–S990 (27 new source entries; 27 retained references), 14 regional/international screen rows, 12 technical/traceability families, 20 open gates and one executed reference (33 total). 28,800 fictional scope checks, 19,683 exact evidence reuse checks, zero disagreements; deterministic results reproduced twice. G30 remains partial; full normative and regional legal review outstanding. No new operation, gameplay, reality-gap or biomimetic IDs, no real machine control, mandatory dependencies, GitHub writes or controller submissions. Next G38 remaining dependency qualification: reuse existing receipts and identify actual access/toolchain blockers, avoid repeated reconnaissance. Then reconcile breadth-pass blockers and prepare evidence-driven consolidation without claiming completeness.


## Phase XXXIV — remaining cross-project reuse and qualification

155. [Targeted research](research/117-remaining-cross-project-qualification.md), [qualification refinement](design/118-cross-project-qualification-refinement.md), [gates](validation/119-phase-XXXIV-gates.md).
156. [Follow-up receipts and dispositions](registers/fleet-qualification-followup.json), [local Python AST helper](tooling/python_reuse_screen.py), [actual static screen](experiments/python-reuse-screen-results.json).

Adds S991–S1007 (17 pinned file sources at four previously inspected commits), nine provisional follow-up dispositions, 17 open qualification gates; three Archeion files share 12 exact selected top-level function blocks, candidate Golusoris JCS compatibility not established. Actual 36-script Python census, 278 function definitions, no exact full-function AST duplicate groups; 16 direct utility call sites; identical output twice plus helper fixture passed. This is static audit evidence, not a new synthetic oracle (33 retained). Private/local access, actual release/feature builds, platform/license and semantic validation remain blocked; G38 partial. No mandatory dependencies, upstream writes, controller submissions, operation/gameplay/reality-gap/biomimetic additions or architecture freeze. Next breadth-pass evidence/blocker reconciliation and consolidation preparation; all five partial tracks retained.


## Phase XXXV — comprehensive research reconciliation

157. [Reconciliation findings](research/120-comprehensive-reconciliation.md), [consolidation preparation](design/121-consolidation-preparation.md), [gates](validation/122-phase-XXXV-gates.md).
158. [Review bundles and blockers](registers/corpus-reconciliation.json), [structural helper](tooling/reconcile_corpus.py), [actual baseline screen and replay receipts](experiments/corpus-reconciliation-results.json).

All 33 numerical references replayed byte-identically on Python 3.13.5; 261 prior file hashes verified. Screened 1,007 source IDs, 3,149 exact JSON source-ID occurrences, 298 local inline file links, 394 operation rows, 205 parent relations, 186 gaps and 134 gameplay candidates. Corrected stale evidence index, linked two existing documentary sources to collectibles without C0 promotion. Six exact URL groups; historical schema example and 39 cross-family parent links need semantic adjudication; 13 forestry model rows require owner mapping. Twelve provisional review bundles cover all 39 tracks without creating new modules or controller tasks. All five partial tracks retained; no architecture freeze, runtime or new numerical experiment. Next canonical contract consolidation and typed relation review.


## Phase XXXVI — canonical contracts and semantic consolidation

159. [Semantic consolidation](research/123-semantic-consolidation.md), [shared contract refinement](design/124-canonical-semantic-contract.md), [gates](validation/125-phase-XXXVI-gates.md).
160. [Operation intent and relation crosswalk](registers/semantic-operation-crosswalk.json), [model owner routing](registers/semantic-model-ownership.json), [reality gap routing](registers/semantic-gap-routing.json), [shared contract index and state axes](registers/semantic-contract-index.json), [resolved illustrative example](contracts/example-machine-resolved.json).
161. [Read-only structural checker](tooling/validate_semantic_crosswalk.py), [actual static results](experiments/semantic-crosswalk-results.json).

All 394 operation IDs routed to 16 proposed intent classes; all 205 legacy parent links typed (146 related, 38 possible component, 21 possible variant). No inheritance or aliases. 296 existing model rows across 24 registers normalized (256 existing, 40 provisional explicit routes), all 186 gaps routed, 20 shared contract facets, 125 model references and 11 independent state/provenance axes. Two manifest examples pass schema validation; new example resolves names without an automatic migration. Static checker repeats byte-identically and refuses all 13 in-memory negative fixtures. The 33 prior numerical references remain unchanged and were not replayed this phase. No native capability promoted, architecture frozen, dependencies selected or controller work submitted. Five partial tracks and discovery closure still open. Next mathematical algorithm/solver-family and acceptance-gate consolidation, then map to existing work packages.


## Phase XXXVII — mathematical and algorithmic consolidation

162. [Mathematical synthesis](research/126-mathematical-and-algorithmic-consolidation.md), [shared kernel qualification contract](design/127-mathematical-kernel-contract.md), [gates](validation/128-phase-XXXVII-gates.md).
163. [Mathematical reuse crosswalk](registers/mathematical-reuse-crosswalk.json), [structural checker](tooling/validate_mathematical_crosswalk.py), [static results](experiments/mathematical-crosswalk-results.json).
164. [Shared layered-search reference](experiments/shared_kernel_oracle.py), [synthetic results](experiments/shared-kernel-results.json).

All 296 model rows routed to 18 provisional review families across 24 registers: 97 shared-kernel candidates, 68 domain models, 125 supporting contracts and six adaptive/intelligence rows. The original model row fingerprints, owners, alternatives and gates are retained. 400 independent finite-horizon comparisons across four adapters, 12,584 enumerated schedules, zero disagreements; 25 false optima/feasibilities when intermediate constraints are ignored. New numerical reference and static checker repeat byte-identically, 11 negative structural mutations rejected. The 33 previous numerical references remain unchanged and were not rerun. No new source/operation/gap/gameplay IDs, no solver/dependency selection, native validation, GitHub changes or controller submissions. Five partial tracks and discovery closure outstanding. Next acceptance-gate reconciliation and dependency-ordered controller handoff preparation.


## Phase XXXVIII — acceptance-gate reconciliation and controller handoff

165. [Global acceptance reconciliation](research/129-global-acceptance-reconciliation.md), [handoff contract](design/130-acceptance-and-controller-handoff.md), [gates](validation/131-phase-XXXVIII-gates.md).
166. [Qualified gate index](registers/acceptance-gate-index.json), [existing-package handoff and views](registers/implementation-handoff.json), [structural checker](tooling/consolidate_acceptance.py), [results](experiments/acceptance-consolidation-results.json).

718 structured rows in 37 historical validation docs (646 phase gate rows, 28 baseline scenarios, 18 package exits, 11 native measurement scenarios, nine metric categories, six non-negotiables); 26 repeated short-label groups; 47 explicit and 671 new provisional row routes. All 296 models, 186 gaps, 34 legacy roadmap entries mapped; 40 inherited evidence artifacts hash verified, not replayed. 18 existing package views, 35 hard and 22 conditional edges, acyclic both hard and fully expanded; no scope-independent activation from conditional pools. 16 negative structural mutations rejected, two identical result executions. No new numerical oracle, production qualification, dependency selection, GitHub writes or controller submission. Five partial tracks and two-pass discovery closure still open. Next: scope-bound discovery pass A and independent pass B; do not claim saturation or submit a controller backlog.


## Phase XXXIX — independent gap-discovery pass A

167. [Discovery A research](research/132-discovery-pass-a.md), [contract refinements](design/133-discovery-a-contract-refinements.md), [supplemental open gates](validation/134-phase-XXXIX-gates.md).
168. [Discovery and evidence overlay](registers/discovery-pass-a.json), [exact mass and quality reference](experiments/discovery_a_quality_oracle.py), [results](experiments/discovery-a-quality-results.json).

Four material findings (post-harvest conditioning/lot evidence, visual herd versus actual custody, presence-scoped roleplay automation, real facility isolation/work authorization), 17 new documentary sources S1008–S1024, 11 provisional operation refinements held outside the 394-row legacy register, 11 supplemental validation rows. New deterministic reference: 600 drying balances, 45,533 enumerated water quantities, 441 heterogeneous-lot cases (82 average-only false clears), 128 sample-scope checks (63 identity-only false admissions); all assertions pass, identical bytes twice. No runtime or physical qualification, no controller or repository changes. Historical v0.38 gate/evidence/handoff indexes remain snapshots; the overlay records new candidates, routes and evidence explicitly for reconciliation. Pass A is targeted, not broad saturation; zero successive no-material passes. Next independently framed discovery B and continued gap research.


## Phase XL — independent gap-discovery pass B

169. [Discovery B research](research/135-discovery-pass-b.md), [contract refinement](design/136-discovery-b-contract-refinements.md), [supplemental gates](validation/137-phase-XL-gates.md).
170. [Discovery B overlay](registers/discovery-pass-b.json), [history and solute oracle](experiments/discovery_b_history_oracle.py), [results](experiments/discovery-b-history-results.json).

Three material findings: external equipment contact/hygiene; internal carryover and sequence-dependent changeover; root-zone solute state beyond water volume. S1025–S1041 (17 new sources); 10 staged refinements and 12 supplemental gate rows outside v0.38 historical indexes. 240 scheduling fixtures, 100,800 orders, 117 setup-blind false feasibilities, 480 tracer cases/2,400 steps and 256 fictional evidence checks. Reference assertions pass; identical bytes twice. No qualified runtime, real-world control, new mandatory dependency, GitHub modification or controller submission. Both targeted passes found material gaps; zero consecutive no-material passes. Next: reconcile both overlays into current review crosswalk and run further broad discovery passes; retain five unresolved evidence tracks.


## Phase XLI — discovery reconciliation and engineering depth

171. [Discovery C and reconciliation research](research/138-discovery-reconciliation-and-engineering-depth.md), [contract refinement](design/139-discovery-reconciliation-contract.md), [gates](validation/140-phase-XLI-gates.md).
172. [Discovery C overlay](registers/discovery-pass-c.json), [current unified review projection](registers/discovery-reconciliation.json), [read-only checker](tooling/reconcile_discovery.py), [static results](experiments/discovery-reconciliation-results.json).
173. [Engineering reference](experiments/discovery_c_engineering_oracle.py), [results](experiments/discovery-c-engineering-results.json).

14 new source entries S1042–S1055; three material findings (dynamic wheel-load/traction and soil history; duty spectra and as-built repair/manufacturing evidence; shared hazard groups and service dependencies). A/B/C unified additive projection: 10 findings, 29 staged refinements, 35 supplemental gates, 753 total structured gate rows, 43 prior evidence paths, same 394 legacy operation IDs and 18 package views. No promotion or controller submission; historical v0.38 acceptance checker still byte-identical. New reference: 160 graphs/40,960 subsets/491,520 fault reachability checks; 92 cheapest singleton-resilient designs fail group faults, 29 graphs lack group-robust design. 400 matched load-history pairs, 600 scalar tolerance fixtures/9,600 corner checks. New output reproduced byte-identically; not physical or native qualification. Five blocked tracks and zero consecutive no-material passes retained. Next: targeted neglected-interface discovery (reproductive material and genetics, resource substitution, waste/recycling and lifecycle boundaries), then broad scope-bound closure checks.


## Phase XLII — reproductive resources, substitution and circular lifecycle

174. [Discovery D research](research/141-reproduction-substitution-circular-lifecycle.md), [contract refinement](design/142-reproduction-and-circular-resource-contract.md), [supplemental gates](validation/143-phase-XLII-gates.md).
175. [Discovery D overlay](registers/discovery-pass-d.json), [A–D current unified review projection](registers/discovery-reconciliation-v0.42.json), [read-only checker](tooling/reconcile_discovery_v042.py), [static results](experiments/discovery-reconciliation-v0.42-results.json).
176. [Pedigree, substitution and circular startup reference](experiments/discovery_d_circular_oracle.py), [results](experiments/discovery-d-circular-results.json).

19 new sources S1056–S1074, four material findings (reproductive-material identity; biological ancestry; use-specific multi-constituent substitution; causal circular flows, waste status and lifecycle accounting). 13 new staged refinements and 14 supplemental gate rows; A–D current projection 14 findings, 42 refinements, 49 supplemental/767 total gate rows, 44 prior evidence paths and 18 existing packages. A–C projection and checker unchanged and replayed byte-identically; new numerical reference and A–D checker also reproduce byte-identically. 100 pedigree fixtures/25,600 gene-dropping histories/3,600 kinship entries; 240 fictional blends/98,628 vectors/168 quantity-only false feasibilities; 400 circular startup fixtures/4,016 orders/4 endpoint-only false feasibilities. No biological, regulatory, production or native qualification, new mandatory dependencies, repository writes or controller submissions. Previous 37 numerical references not rerun. Five partial tracks retained; zero consecutive no-material passes. Next broaden discovery into food safety/cold chains, occupational ergonomics, service-network and lifecycle accounting; scope closure passes explicitly.


## Phase XLIII — cold chains, food traceability, occupational ergonomics and service networks

177. [Discovery E research](research/144-cold-chain-traceability-ergonomics-service.md), [contract refinement](design/145-cold-chain-and-service-contract.md), [supplemental gates](validation/146-phase-XLIII-gates.md).
178. [Discovery E overlay](registers/discovery-pass-e.json), [A–E current unified review projection](registers/discovery-reconciliation-v0.43.json), [read-only checker](tooling/reconcile_discovery_v043.py), [static results](experiments/discovery-reconciliation-v0.43-results.json).
179. [Thermal history, lineage, service and exposure oracle](experiments/discovery_e_service_oracle.py), [results](experiments/discovery-e-service-results.json).

20 new source entries S1075–S1094; four findings, 12 staged refinements and 14 open supplemental gates. A–E current projection: 18 findings, 54 refinements, 63 supplemental/781 total gate rows, 45 evidence paths and 18 package views. Four bounded synthetic references, 400 thermal fixtures, 200 lineage DAGs, 240 service cases and 240 exposure-moment fixtures; repeated output byte-identical. Historical A–D checker remains byte-identical. No native runtime, food safety, occupational or real-world service qualification, new dependencies, repository writes or controller submissions. Five partial tracks retained; zero consecutive no-material passes. Next: weather extremes, atmospheric hazards, insurance/incident evidence and spatial environmental exposure; explicit breadth checks before closure.


## Phase XLIV — extreme weather, spatial hazards, incident recovery and insurance

180. [Discovery F research](research/147-extreme-weather-incident-and-insurance.md), [contract refinement](design/148-hazard-and-recovery-contract.md), [supplemental gates](validation/149-phase-XLIV-gates.md).
181. [Discovery F overlay](registers/discovery-pass-f.json), [A–F current unified review projection](registers/discovery-reconciliation-v0.44.json), [read-only checker](tooling/reconcile_discovery_v044.py), [static results](experiments/discovery-reconciliation-v0.44-results.json).
182. [Compound, temporal exposure, incident and settlement reference](experiments/discovery_f_hazard_oracle.py), [results](experiments/discovery-f-hazard-results.json).

15 additional source entries S1095–S1109, four material findings, 12 staged refinements and 14 supplemental open gates. A–F additive view: 22 findings, 66 refinements, 77 supplemental/795 total structured rows, 46 evidence paths, same 394 legacy operations and 18 package views. New synthetic reference: 1,771 exact joint-event tables/245 independence-only action disagreements; 240 temporal-route cases/27,947 complete paths/7 false feasible and 55 falsely improved outcomes with departure-only checks; 256 abstract restoration cases/127 expiry-only false admissions; 42 fictional index/local-loss pairs and 256 receipt traces. All assertions pass, repeat output identical; old A–E checker unchanged and reproduces exactly. No physical, insurance, native, legal, dependency or production qualification. No prior numerical oracle rerun, GitHub modification, controller submission or architecture freeze. Five partial tracks retained, zero successive no-material passes. Next: neglected territorial, multi-property and land-use interfaces (tenure, grazing/access, boundaries, cross-farm commons, landscape-scale ecological connectivity and externalities); explicitly distinguish additional high-priority findings from domain-specific low-priority refinements.


## Phase XLV — territorial engineering, shared resources and cross-property externalities

183. [Discovery G research](research/150-territorial-multi-property-and-externalities.md), [contract refinement](design/151-territorial-and-shared-resource-contract.md), [supplemental gates](validation/152-phase-XLV-gates.md).
184. [Discovery G overlay](registers/discovery-pass-g.json), [A–G current review projection](registers/discovery-reconciliation-v0.45.json), [read-only checker](tooling/reconcile_discovery_v045.py), [static results](experiments/discovery-reconciliation-v0.45-results.json).
185. [Territory, basin, cooperation and landscape oracle](experiments/discovery_g_territory_oracle.py), [results](experiments/discovery-g-territory-results.json).

20 new sources S1110–S1129, four material findings, 12 staged refinements and 14 supplemental gates. A–G projection: 26 findings, 78 staged refinements, 91 supplemental/809 total indexed rows, 47 evidence paths, same 394 legacy operations and 18 package views. New finite reference: 1,600 tenure-scope checks; 4,750 fixed-consumption accounting comparisons and 960 return-timing cases; 400 cooperative cost fixtures/1,200 exact share comparisons; 300 landscape scenarios/19,200 enumerated layouts. All assertions pass, two byte-identical runs. Previous A–F checker replay matches archived bytes; earlier numerical references not rerun. No actual native, legal, cadastral, hydrological or ecological validation; no dependencies selected or GitHub/controller changes. Five blocked tracks and zero consecutive no-material discovery passes remain. Next: spatial/temporal data assimilation, sensor observability, communication outages and distributed measurement for multi-property and real-world transfer; check prior evidence and avoid merely renaming existing models.


## Phase XLVI — distributed sensing, observability and measurement infrastructure

186. [Discovery H research](research/153-distributed-sensing-and-observability.md), [observation evidence contract](design/154-observation-evidence-contract.md), [supplemental gates](validation/155-phase-XLVI-gates.md).
187. [Discovery H overlay](registers/discovery-pass-h.json), [A–H current review projection](registers/discovery-reconciliation-v0.46.json), [read-only checker](tooling/reconcile_discovery_v046.py), [static results](experiments/discovery-reconciliation-v0.46-results.json).
188. [Observation and uncertainty oracle](experiments/discovery_h_observation_oracle.py), [results](experiments/discovery-h-observation-results.json).

16 new source entries S1130–S1145; four material findings, 12 staged refinements and 14 supplemental gates. A–H projection: 30 findings, 90 staged refinements, 105 supplemental/823 total indexed rows, 48 evidence paths, same 394 legacy operations and 18 packages. Four exact finite references: 576 freshness/scope checks and 1,125 as-of history checks (275 receipt-only false admissions, 600 hindsight changes); 100 shared-error fixtures/4,960 error histories (80 independence underestimates); 120 placement cases/7,680 subsets/23,040 rank checks (106 cheapest nominal designs fail at least one modeled group loss, 79 feasible resilient designs); 300 weighted spatial cases/27,716 completions (91 unsupported observed-only admissions, 147 unresolved). Zero disagreements; identical bytes twice. Prior A–G checker byte-identical; baseline 349 hashes verified. No actual FS25, field sensing, estimator calibration, network or safety validation; previous 41 numerical references not rerun. No dependency selection, new module, GitHub modification or controller submission. Five blocked tracks and zero consecutive no-material discovery passes remain. Next: plant and livestock health, epidemic/spatial spread, pest resistance, treatment lifecycle and independent evidence; explicitly distinguish already researched scouting and biological models from new high-priority gaps.


## Phase XLVII — health surveillance, resistance classification and treatment lifecycle

189. [Discovery I research](research/156-health-surveillance-resistance-and-treatment.md), [health evidence contract](design/157-health-evidence-and-treatment-contract.md), [supplemental gates](validation/158-phase-XLVII-gates.md).
190. [Discovery I overlay](registers/discovery-pass-i.json), [A–I current review projection](registers/discovery-reconciliation-v0.47.json), [read-only checker](tooling/reconcile_discovery_v047.py), [static results](experiments/discovery-reconciliation-v0.47-results.json).
191. [Health evidence oracle](experiments/discovery_i_health_oracle.py), [results](experiments/discovery-i-health-results.json).

12 new sources S1146–S1157; four material findings, 12 staged refinements and 14 supplemental open gates. A–I projection: 34 findings, 102 staged refinements, 119 supplemental/837 total indexed rows, 49 evidence paths, same 394 legacy operations and 18 packages. Four bounded fictional references: 120 inspection fixtures/11,344 hidden states; 200 temporal record graphs/1,600 graph worlds; 324 technical classification cases; 480 lot-scope/release cases. No disagreements, identical output twice. Prior A–H structural checker byte-identical; 358 baseline hashes verified. No actual FS25, disease transmission model, treatment protocol, physical, legal or clinical validation. Previous 42 numerical references not rerun. No dependency selection, new module, repository modification or controller submission. Five blocked tracks and zero consecutive no-material discovery passes remain. Next: workforce, skill acquisition, staffing calendars, human/robot allocation, accessibility beyond cab controls, service continuity and organizational knowledge.


## Phase XLVIII — workforce, competence and organizational continuity

192. [Discovery J research](research/159-workforce-skills-and-organizational-continuity.md), [workforce and knowledge contract](design/160-workforce-and-knowledge-contract.md), [supplemental gates](validation/161-phase-XLVIII-gates.md).
193. [Discovery J overlay](registers/discovery-pass-j.json), [A–J current review projection](registers/discovery-reconciliation-v0.48.json), [read-only checker](tooling/reconcile_discovery_v048.py), [static results](experiments/discovery-reconciliation-v0.48-results.json).
194. [Workforce reference oracle](experiments/discovery_j_workforce_oracle.py), [results](experiments/discovery-j-workforce-results.json).

16 new sources S1158–S1173; four provisional material findings, 12 staged refinements and 14 supplemental open gates. A–J view: 38 findings, 114 staged refinements, 133 supplemental/851 indexed rows, 50 prior evidence paths, 394 legacy operation candidates and 18 packages. Four bounded fictional references: 9,375 quota histories/37,500 transitions; 240 staffing cases/25,691 assignments; 120 continuity fixtures/4,696 hypothetical training subsets/18,784 absence checks; 512 handover evidence combinations. Reference assertions pass, identical output across two executions. Prior A–I checker reproduced archived output; all 367 baseline hashes verified before modification. No actual native, real workforce, safety, legal, dependency or production qualification. No new dependencies, repository changes or controller submissions. Previous 43 numerical references not rerun. Five blocked tracks and zero successive no-material discovery passes remain. Next: procurement, supply disruption, market formation, spare-part and service interoperability, and uncertain resource substitution, explicitly screen against previously researched commercial, circular, service and territorial contracts.

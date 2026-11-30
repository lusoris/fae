# 43 — Research completeness challenge and expanded discovery frontier

2026-11-29. This document supersedes the earlier implied next step of final architecture consolidation. It preserves every prior research topic and baseline. Phase IX decisions are provisional; Phase X standards mapping is not a declaration of compliance. No final architecture, production dependencies, license or exhaustive coverage claims. FS25 first; physical material transport; human participation; offline and voluntary funding; real-world transfer only as independently reviewed future research.

## What was audited

Read the existing cumulative README, canonical ownership table, operation/capability crosswalk, prior research headings, source register and standards draft. Existing register contains 131 operation candidates, all unverified in game (122 C1 candidate, eight C1 gameplay-only, one C0 gap). This is a seed list, not the denominator of all installed operation/configuration pairs. Counting sources does not measure coverage, quality, or number of independent papers. 18 provisional owners are useful hypotheses, not a quota. The audit has not read every paper, complete standard or code file. Runtime access remains absent.

Targeted additional web searches were performed for native missions, wear and building APIs, service/repair mods, water and rice, TerraFarm/earthwork, facility siting, machinery maintenance, irrigation, contracts, finance and markets. S379 onward record selected useful evidence. Existing S112 (constructible), S132 (emergencies), S201 (machinery costs) are reused rather than duplicated. No inference that a ModHub listing is an available programming interface. Search result coverage is not bibliographic saturation. No code taken from any project.

## Discoveries that materially expand the research

**Physical site development (S383–391).** TerraFarm exposes equipment-driven terrain changes, material choices, machine configurations and multiplayer permissions. Its release notes describe shovel/terrain collision and material-transfer behavior. Mining Layers is an additional compatibility lead; current repository description says source is no longer published. Do not make a paid or closed mod a prerequisite. In real research, Terenzi/Hutter partition excavation into site mapping, desired geometry, machine pose sequencing and local excavation trajectory. Peng et al. formulate multi-visit haul routing. These suggest a general terrain-work operation: target surface revision, observed excavation, excavation versus fill material, source/destination custody, changing traversability, machine envelope and independently checked work result. A cut/fill model must account for density, swell/shrink and game material units rather than invent stock. Integrate existing mod through reviewed interfaces if feasible; else defer to a later compatible extension. Deeper research: geotechnical model limits, survey accuracy, site access, work quality, excavation stability and scope; only game execution in this project stage.

**Maintenance (S379, S392–396).** GIANTS Wearable exposes damage and repair cost. Its documented repair method charges the owning farm server-side then clears damage; this is not a physical workshop workflow by itself. Advanced Maintenance, Extended Vehicle Maintenance and Realistic Vehicle Service advertise overlapping effects; they must not all independently set failure/repair rates. The 2026 Zhang et al. qualitative review synthesizes 195 studies but identifies weak end-to-end fleet prognostics and repair-verification evidence. Add remaining work vs remaining service capacity, planned service windows, physical recovery, repair verification, unknown condition and player override as planner constraints. No automated hardware diagnosis/repair claim. Research preventive versus condition-based vs run-to-failure policies, not necessarily choose ML first.

**Water and energy (S381,S397–401,S407).** Rice Field Control advertises use of native flooding, while Manual Field Flooding requires nearby water supply and Greenhouse Automatic Watering is billed automatic supply. These differ fundamentally in observed physical custody. Model transfer through actual tankers or modeled pipe connections; native virtual supplies must be classified as explicit shortcuts, not normal autonomous physical logistics. EPA EPANET is an independent pressurized-water network reference with pump, valve, head and energy models; slurry or solids need separate validated constitutive behavior. Irrigation scheduling research integrates pump and branch capacity with energy prices. The official Pumps N Hoses content extends slurry, manure separation and biogas. The native hourly income specialization does not alone prove production of joules or kWh. Distinguish inventory, energy and monetary ledger effects, no artificial generation unless selected realism extension implements it.

**Infrastructure and investment (S382,S406,S201).** Site design is a first-class planning problem: layout barn, silo, workshop, factory, road, circulation and loading positions while preserving accessibility, available land and future expansion. Compare facility location, capacitated layout, routing and multi-objective alternatives. Build proposal is not automatic purchase or permission; player authorizes expensive or destructive actions. Candidate sites need terrain/clearance and utility checks; FS is not a real engineering design validation. Use proposed layouts in shadow simulation before changing savegame.

**Contracts and economics (S380,S402–405).** Native MissionManager distinguishes mission identity, farmland permission, cancellation and completion; FAE internal tasks are not mission payouts. Dynamic Market advertises product group price changes and volume-dependent station price pressure. Bank and Credit exposes richer financing. Snow Contracts describes periodic payment rather than a standard mission. FAE needs demand, permissions, budget, transaction authority, completion evidence and settlement semantics across native and modded contracts. No fake mission completion or double payment. The planner should compare full lifecycle costs, time/cash constraints and alternate assets; preserve player control of purchases, borrowing and business goals. No real investment or credit advice inferred from simulated prices.

## Expanded research frontier

Status classes are qualitative and deliberately conservative. `substantial_screen` means a dedicated initial pass exists, not that the domain has been fully researched. `partial` and `shallow` indicate increasing scope gaps. Priority P0 denotes evidence/platform prerequisites, P1 direct game engineering, P2 retained deeper or transfer topics; it is not an exclusion list. See machine-readable register for complete next questions and closure artifacts.

| ID | Domain | Status | Priority | Required next evidence |
|---|---|---|---|---|
| G01 | Installed base game, DLC, map and mod census | partial | P0 | Versioned installed census + operation applicability and unsupported matrix |
| G02 | Runtime bridge, packaging and execution budgets | partial | P0 | Authorized runtime probe suite, benchmark traces, distribution constraints |
| G03 | Whole-mod compatibility and effect ownership | partial | P0 | Versioned effect registry and conflict/rollback tests |
| G04 | Road, rail, water and aerial motion | substantial_screen | P1 | Mode-specific controller evidence and cross-mode transfer tests |
| G05 | Generic implement manipulation and work quality | partial | P1 | Motion and action templates, held-out machine compatibility suite |
| G06 | Fleet and supply-chain execution | substantial_screen | P1 | FS25 scenario replay vs AD/CP/OD/native and independent algorithm suite |
| G07 | Construction, earthwork and mining | shallow | P1 | Terrain-work contracts + real/sim material balance and earthmoving benchmark |
| G08 | Farmstead and industrial site layout | shallow | P1 | Site layout optimizer research, candidate plan schema and route-feasibility fixtures |
| G09 | Maintenance, failure and recovery | shallow | P1 | Maintenance research model, failure and resource scheduling benchmark |
| G10 | Irrigation, water, drainage and fluid networks | shallow | P1 | Physical water-flow contract, EPANET comparison and runtime probe matrix |
| G11 | Energy systems and electrification | partial | P1 | Multi-energy balance and dispatch model, observable vs shadow effect mapping |
| G12 | Financial lifecycle and markets | partial | P1 | Scenario planning/NPV oracle and native finance ledger reconciliation |
| G13 | Contracting and multi-farm businesses | partial | P1 | Contract-to-job contract and multiplayer financial reconciliation |
| G14 | Crop science, rotations and nutrition | substantial_screen | P2 | Calibrated simulation provider baselines and source-quality matrix |
| G15 | Plant protection and scouting | partial | P2 | Sensing and treatment coverage benchmark, reviewed research datasets |
| G16 | Specialty crops and protected cultivation | partial | P2 | Crop family × operation × equipment compatibility fixtures |
| G17 | Livestock, animal welfare and feed systems | substantial_screen | P2 | Species-provider comparison and native feed/animal-state tests |
| G18 | Forestry and timber supply chain | partial | P2 | Timber operation benchmark and tree/wood quality observation contract |
| G19 | Aquaculture, marine and offshore logistics | partial | P2 | Game-native workflows + research-model sensitivity and physical cargo fixtures |
| G20 | Industrial production, warehousing and packaging | partial | P2 | Physical warehouse and production scheduling benchmark |
| G21 | Municipal, winter, landscaping and emergency gameplay | shallow | P2 | Operation and permissions matrix for non-farm services |
| G22 | Environmental and ecological performance | partial | P2 | Transparent environmental objectives and uncertainty report |
| G23 | Geospatial data, terrain and dynamic maps | substantial_screen | P1 | Actual installed map census, delta invalidation and geometry benchmark |
| G24 | Specialized AI and learning | substantial_screen | P2 | CPU evaluation and no-AI fallback evidence |
| G25 | Human factors, accessibility and input devices | partial | P1 | Usability test matrix with manual/cooperative/auto handover |
| G26 | Multiplayer state, persistence and multiplayer economics | partial | P1 | Fault-injection runtime tests and scoped multiplayer test logs |
| G27 | Studio, camera, broadcast and replay | partial | P2 | Renderer capability report and real observer demonstration |
| G28 | Data, provenance and scientific benchmark infrastructure | partial | P0 | Versioned experiment and evidence registry with data hashes |
| G29 | Headless simulation and sim-to-real | partial | P2 | Backend-neutral replay and validation plan, simulator discrepancy report |
| G30 | Standards, global law and interoperability | partial | P2 | Clause-to-requirement traceability and jurisdiction-specific review |
| G31 | Software and dependency lifecycle | partial | P0 | Auditable dependency shortlist and complete selected-corpus audit |
| G32 | Community, onboarding and content authoring | partial | P2 | SDK and governance design, compatibility submission and review lifecycle |
| G33 | Product scope, release and regression strategy | partial | P0 | Revised prioritized backlog after research closure gate |
| G34 | Operational cybersecurity and abuse resistance | partial | P1 | Threat model, fuzz targets, privilege and negative test suite |
| G35 | Non-operational gameplay and player choice | shallow | P2 | Explicit play-first scope and no unwanted auto-execution tests |
| G36 | Long-running simulation and time semantics | partial | P1 | Long-duration scenario/restart and clock reconciliation matrix |

## Discovery method and gates before final consolidation

1. Maintain separate discovery, evidence appraisal and design-decision ledgers. Capture queries, date, search source, result inclusion/exclusion reasons, DOI/commit/version, artifact location, license, scope and limitations. Deduplicate source identifiers now only for bookkeeping; do not discard alternatives or prematurely collapse distinct mechanisms. Use review bibliographies, backward/forward citations, related datasets and baseline implementations. Screen relevant research across engineering domains and languages, with databases/access limitations documented.
2. Build a gameplay taxonomy from official base game/DLC/patch/mod categories, then an installed runtime census. Keep object identity and machine/attachment configurations separate from operation types. Compare documentary coverage to actual accessible runtime objects and variants. For every operation record support level (unknown, discoverable, observable, controllable, assisted, autonomous tested, unsupported), conditions, permissions, observed effect, failure modes and benchmark. Manual play remains a supported state; no silent substitution for unknown capabilities.
3. For each scientific problem, identify independent candidate methods, common assumptions, objective/constraint differences, computational budget, evidence quality, reference datasets, calibration needs, software/license availability and fallback. No universal claims from one synthetic example or abstract. For each dependency, run small build/profile/license checks before promotion. For each realism effect, observe native rules first, then decide whether to adopt, shadow, integrate or modify after tests.
4. Proposed saturation rule: after initial targeted work, run at least two independent follow-up search rounds for each priority domain (different terms/source families and citation chasing). Record new **material** capability/model/constraint/effect/dependency discoveries, not just number of sources. If either round produces a material gap, reopen that domain; if both produce none, label `screen_saturated_within_scope` only for the declared search boundary. This is a pragmatic research governance threshold, not proof that the literature is exhausted. Missing full text, data, licenses, runtime or unaddressed contradiction stay explicit. No source quota or mandatory date cutoff beyond documented access date.
5. Require explicit closure artifacts in each track. Before architecture freeze, review unresolved P0/P1 items and either obtain evidence or record a conditional decision, owner and consequence. Do not freeze merely because a research phase was marked checked. Runtime blockers should lead to test tasks and provisional interfaces, not unverifiable support claims. More distant P2 work can be deferred only with retained requirements and documented rationale; no claim of complete research for deferred tracks.
6. Final deduplication occurs after this discovery and appraisal. Canonicalize semantic responsibilities, separate genuinely independent failure protections, compare alternative implementations, and choose reusable kernels based on performance, quality, licensing and maintenance. Reopen module boundaries if evidence requires it. Preserve historical decisions with supersession rather than overwriting rationale. Build a phased implementation plan, not a big-bang rewrite.

## Recommended next tranche

P0 game-census and evidence infrastructure should proceed in parallel with documentary research where access permits. First deeper domain package: construction/earthwork/mining, farmstead/infrastructure layout, utilities/water/energy, maintenance and asset economics. Next: production/industrial operations, specialty agriculture, contracting/services, plant protection/environment, then platform and actual benchmark work. This sequencing is a recommendation, not a restriction on discovery. New findings can open new tracks. Actual game and full-corpus access remain missing; no game execution, full text systematic review, data acquisition or dependency benchmark was conducted in this pass.


## Phase XVIII additions

G18 forestry has dedicated initial screening (67,68,71); G38 cross-project reuse and G39 biomimetics are partial tracks. Refer to the machine-readable frontier for current statuses (the table above is historical). Existing G01–G37 retained, no freeze. Full cross-repository source, runtime, dependency and biological-transfer validation remain open. Controller intake is a proposal, not an executed workflow. Biomimetic exploration complements rather than redirects the game-first sequence.


## Phase XXI follow-up

G25/G26/G27 have dedicated follow-up initial screening (78–80, cooperative-models, handover oracle). G35, G38 and G39 remain open; no new biomimetic family or dependency decision without primary evidence. Current counts and statuses in machine-readable register; next G05 implement manipulation/work quality. No final freeze.


## Phase XXVI follow-up

G32/G33 now have dedicated initial screens (93–95). Current frontier register remains authoritative: G01–G03, G30, G35, G37–G39 partial. Actual runtime, private repository access, scientific validation, full standards and architecture closure outstanding. New static regression reference is not actual game testing. Next G37 deeper transfer and calibration, G39 biomimetics, G35 protected gameplay; P0 blockers should be pursued as authorized.


## Phase XXXI follow-up

G02 remains partial/P0: host-only local file exchange and synthetic queue/delta reference added, not native bridge qualification. G01/G02/G03/G30/G38 remain partial. Next G03 whole-mod effects and compatibility. No architecture freeze.

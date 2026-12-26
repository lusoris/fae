# 10 — Source and evidence register

Access/review date: 2026-11-29. S01–S33 are inherited baseline entries; selected were rechecked in phase II. S34 onward are new phase-II entries. Paper metadata and selected findings, not a full-text audit of every paper. Original summaries, no standards text reproduced. URLs and pinned repository snapshots enable later review. A source is not a blanket endorsement. Public descriptions and abstracts do not establish compliance, field validity or integration feasibility.

| ID | Source | What it establishes / limitation |
|---|---|---|
| S01 | [AutoDrive, pinned source tree](https://github.com/Stephan-S/FS25_AutoDrive/tree/8fc6741a4e5c4cd6dca1104076de124280355563) | Snapshot structure and selected code, MIT license; no profiling |
| S02 | [Courseplay, pinned source tree](https://github.com/Courseplay/Courseplay_FS25/tree/518b0ea1467c50ab5b5c460f4d5a287285039310) | Snapshot structure, algorithms by implementation names, tests, GPLv3 license; not full code audit |
| S03 | [AutoDrive issues](https://github.com/Stephan-S/FS25_AutoDrive/issues) | User reports; reproduction pending |
| S04 | [GIANTS FS25 AISystem LUADOC v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=3&class=154&version=script) | Navigation map, road splines and AI jobs are documented; runtime access and newer build compatibility untested |
| S05 | [Courseplay official ModHub](https://www.farming-simulator.com/mod.php?mod_id=331515&title=fs2025) | Described field, bale, silo and harvest functionality; not independently tested |
| S06 | [FS25 Workflow Manager documentation](https://cschoch.github.io/FS25_WorkflowManagerDocs/docs/intro) | Configured workflows and multiple vehicle support; compare rather than duplicate |
| S07 | [VDTelemetry repository](https://github.com/VertexDezign/VDTelemetry), [command/data reference](https://github.com/VertexDezign/VDTelemetry/blob/main/vdTelemetry/Readme.md) | JSON telemetry and XML command bridge; not proof of all-machine control or real-time guarantees |
| S08 | [GIANTS Precision Farming 3.0](https://www.farming-simulator.com/dlc-detail.php?country=gb&dlc_id=fs25precisionfarming&lang=en) | Official feature set incl. soil types, variable rate, tramlines, PWM and section control |
| S09 | [Climate Profiles ModHub](https://www.farming-simulator.com/mod.php?mod_id=367391) | Author-described template-based weather and wetness warnings; validation and compatibility pending |
| S10 | [Cinema Camera for FS25](https://olahaldor.itch.io/cinemacamfs25) | Author reports multiplayer support; independent simultaneous camera feeds not established |
| S11 | [Höffmann et al., Optimal guidance track generation for precision agriculture (2024)](https://doi.org/10.1002/rob.22286) | Coverage planning review; decomposition of guidance, sequencing and drivable paths |
| S12 | [Fields2Cover](https://github.com/Fields2Cover/Fields2Cover), [docs](https://fields2cover.github.io/) | Reference coverage implementation, C++/Python and ROS integration; current docs 2.1.1, BSD-3-Clause declared; dependency review before reuse |
| S13 | [Soil2Cover (2025)](https://doi.org/10.1007/s11119-025-10250-4) | Soil-aware coverage; selected full HTML examined in phase II; modeled compaction result, no independent reproduction; 2.1.1 docs do not establish inclusion of Soil2Cover |
| S14 | [Control System for the Navigation of the Agricultural Robots: A Review (2026)](https://doi.org/10.1002/rob.70199) | Review of control strategies and robot platforms; source for further bibliography |
| S15 | [Application of Navigation Path Planning and Trajectory Tracking Control Methods for Agricultural Robots](https://doi.org/10.3390/agriculture16010064) | Review of navigation and tracking research; limitations in comparability and validation |
| S16 | [Li et al., Lifelong Multi-Agent Path Finding in Large-Scale Warehouses (2021)](https://doi.org/10.1609/aaai.v35i13.17344) | Rolling-horizon collision resolution in warehouse simulations; agricultural transfer unproven |
| S17 | [Google OR-Tools vehicle routing](https://developers.google.com/optimization/routing/) | Capacity, time windows and resource constraints; bounded solver baseline |
| S18 | [Project Chrono terrain models](https://api.projectchrono.org/vehicle_terrain.html) | Physics simulation including deformable terrain; calibration and compute cost remain |
| S19 | [Gazebo ROS 2 interoperability](https://gazebosim.org/docs/latest/ros2_interop/) | Robot simulation communication and integration, not evidence of agricultural fidelity |
| S20 | [AgOpenGPS](https://github.com/agopengps-official/AgOpenGPS), [documentation](https://docs.agopengps.com/software/what-is-agopengps/) | Guidance and section control; project notes active development moved to Avalonia version; inspect current successor |
| S21 | [AEF functionality concept](https://www.aef-online.org/aef-tour/), [TIM](https://www.aef-online.org/about-us/activities/tractor-implement-management-tim.html) | Standardized supported tractor/implement interaction and authorization; no universal arbitrary control |
| S22 | [ISO 18497-1:2024](https://www.iso.org/standard/82684.html) | Public abstract: design principles; excludes forestry and public-road operation; full text not reviewed |
| S23 | [ISO 18497-2:2024](https://www.iso.org/standard/82686.html) | Public abstract: obstacle protection; full text not reviewed |
| S24 | [ISO 18497-3:2024](https://www.iso.org/standard/82687.html) | Public abstract: autonomous operating zones; full text not reviewed |
| S25 | [ISO 18497-4:2024](https://www.iso.org/standard/82688.html) | Public abstract: verification and validation; full text not reviewed |
| S26 | [ISO 25119-1:2018](https://committee.iso.org/standard/69025.html?browse=ics) | Public abstract: safety-related control systems; other parts and amendments pending |
| S27 | [EU Machinery Regulation 2023/1230 consolidated 27 July 2026](https://eur-lex.europa.eu/eli/reg/2023/1230/en) | Legal reference, including autonomous mobile machinery; determine applicability with specialist advice |
| S28 | [OBS WebSocket](https://github.com/obsproject/obs-websocket) | Local OBS control and scene switching; does not supply a second game renderer |
| S29 | [GIANTS FS25 manual portal](https://manuals.giants-software.com/) | Candidate reference for game operation and supported multiplayer; verify relevant documentation against game build |
| S30 | [Cooperative Spatio-Temporal Scheduling of Combines and Grain Carts with a Tool-Calling Agent for Unmanned Wheat Harvest](https://www.mdpi.com/2076-3417/16/23/11772) | Liu et al., 27 Nov 2026; DOI 10.3390/app162311772. Publisher abstract and reported simulation results checked; full methods, data and independent reproduction pending |

| S31 | [AgGateway ADAPT Standard](https://adaptstandard.org/), [schema repository](https://github.com/AgGateway-ADAPT/Standard) | Current site describes v2.0, JSON/GeoParquet/GeoTIFF and data conventions; evaluate schema mapping and license before adoption |
| S32 | [Japan MAFF safety guidance revision, 27 March 2026](https://www.maff.go.jp/j/press/nousan/gizyutu/260327.html) | Official notice adds remotely supervised combines and a public-road regulatory overview; full guidance and applicability pending |
| S33 | [llama.cpp parsing documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/development/parsing.md) | JSON-schema-derived grammar is documented; output semantics and CPU performance require tests |

| S34 | [Mier et al. Fields2Cover, 2023](https://doi.org/10.1109/LRA.2023.3248439) | Scientific publication for S12; dedupe as one algorithm family, retain paper and implementation evidence. |
| S35 | [Continuous Curvature Path Planning for Headland Coverage With Agricultural Robots, 2024](https://doi.org/10.1002/rob.22489) | Headland corner planners, border adherence and curvature continuity; selected abstract. |
| S36 | [Dolgov et al., Path Planning for Autonomous Vehicles in Unknown Semi-structured Environments, 2010](https://doi.org/10.1177/0278364909359210) | Kinematic search plus optimization; final journal record for earlier 2008 workshop paper; not trailer proof. |
| S37 | [Koenig and Likhachev, D* Lite, 2002](https://ocs.aaai.org/Library/AAAI/2002/aaai02-072.php) | Incremental heuristic search and reuse of previous search work. |
| S38 | [Ljungqvist et al., general 2-trailer planning and path-following, 2019](https://doi.org/10.1002/rob.21908) | Lattice search, stabilization and full-scale experimental vehicle; specific configuration. |
| S39 | [Andreychuk et al., Multi-agent pathfinding with continuous time, 2022](https://doi.org/10.1016/j.artint.2022.103662) | CCBS/SIPP formal family; merge earlier [conference record](https://doi.org/10.24963/ijcai.2019/6) as antecedent, not independent evidence. |
| S40 | [Okumura et al., Priority inheritance with backtracking, 2022](https://doi.org/10.1016/j.artint.2022.103752) | Iterative MAPF; original [2019 proof](https://doi.org/10.24963/ijcai.2019/76) has topology assumptions. |
| S41 | [Garrett et al., Integrated Task and Motion Planning, 2021](https://doi.org/10.1146/annurev-control-091420-084139) | Survey of combined symbolic and geometric planning. |
| S42 | [Exploring the feasibility of autonomous forestry operations, 2024](https://doi.org/10.1002/rob.22300) | Experimental unmanned machine; forwarding tasks and practical decompositions. |
| S43 | [Bochtis et al., Path planning for in-field navigation-aiding of service units, 2010](https://doi.org/10.1016/j.compag.2010.06.008) | Support-machine route planning for input/output operations. |
| S44 | [Nørremark et al., In-Field Route Planning Optimisation and Performance Indicators of Grain Harvest Operations, 2022](https://doi.org/10.3390/agronomy12051151) | Compare optimized plans with 7 Danish field records; capacity/CTF logistics; results conditional. |
| S45 | [Aoshima et al., World Modeling for Autonomous Wheel Loaders, 2024](https://doi.org/10.3390/automation5030016) | Learned loading-cycle state, mass, time and work prediction. |
| S46 | [Crop models and their use in assessing crop production and food security: A review, 2023](https://doi.org/10.1002/fes3.503) | Relative crop-model applicability and model ensembles; not a game model. |
| S47 | [Shi et al., Planning the trajectory of an autonomous wheel loader and tracking via adaptive MPC, 2020](https://doi.org/10.1016/j.robot.2020.103570) | Articulated loader tracking and varying motion; abstract. |
| S48 | [Vu et al., Towards Autonomous Wood-Log Grasping with a Forestry Crane, ICRA 2025](https://doi.org/10.1109/ICRA55743.2025.11127407) | MuJoCo crane benchmark, reported simulated grasping; preprint arXiv:2502.01304 deduplicated. |
| S49 | [Nav2 Smac Planner](https://docs.nav2.org/rolling/configuration_and_development/configuration_guide/planners_plugins/smac/) | Reference implementation of 2D A*, Hybrid A*, lattice; documentation performance not FAE evidence. |
| S50 | [Macenski et al., Regulated Pure Pursuit for Robot Path Tracking, 2023](https://arxiv.org/abs/2305.20026) | Speed regulation reference; preprint record consulted. |
| S51 | [llama.cpp LLGuidance](https://github.com/ggml-org/llama.cpp/blob/master/docs/llguidance.md) | Optional structured decoding; no guarantee of semantic correctness. S33 covers grammar generation. |
| S52 | [reinterpretcat/vrp](https://github.com/reinterpretcat/vrp) | Rust rich VRP solver, Apache-2.0 declared; maintainers describe experimental support. |
| S53 | [Burelli and Preuss, Automatic Camera Control: A Dynamic Multi-Objective Perspective, 2014](https://doi.org/10.1007/978-3-662-45523-4_30) | Virtual camera trajectory/shot optimization; peer-reviewed proceedings record. |
| S54 | [ISO 3691-4:2023](https://www.iso.org/standard/83545.html) | Driverless industrial trucks; 2020 edition withdrawn; draft replacement under development. Public metadata only. |
| S55 | [ISO 17757:2019](https://www.iso.org/standard/76126.html) | Autonomous earth-moving and mining machine-system safety; scope differs from agriculture. Public abstract. |
| S56 | [Kragh et al., FieldSAFE, 2017](https://doi.org/10.3390/s17112579) | Agricultural obstacle detection dataset; recorded Danish mowing scenario, narrow domain. |
| S57 | [FAO AquaCrop](https://www.fao.org/land-water/resources/tools/software/aquacrop/en) | Water-limited crop yield decision support model; calibrate before adoption. |
| S58 | [Realistic Crop Rotation ModHub](https://www.farming-simulator.com/mod.php?mod_id=370461&title=fs2025) | Rotation history and disease simulation; author description, no gameplay validation. |
| S59 | [Universal Autoload](https://github.com/loki79uk/FS25_UniversalAutoload) | Trailer loading zone discovery, bales, pallets, logs; setup and server-specific persistence caveats. |
| S60 | [DTM Mods catalogue](https://dtmmods.com/) | Newer AD Overdrive/CP CourseCorrect, Logistics Hub, ADAddOn, reactive markets and video studio; author claims only; source/license audit pending. |
| S61 | [VDTelemetry setup](https://github.com/VertexDezign/VDTelemetry/blob/main/docs/setup.en.md) | Windows/Proton, additionalInputs dependency; same project as S07, not independent evidence. |
| S62 | [Australian autonomous agricultural machinery Code of Practice, SPAA](https://www.spaa.com.au/resources-spaa/autonomous-vehicles-code-of-practice/) | Industry-led local workplace guidance; not global legal compliance. |
| S63 | [ISO 12100:2010](https://www.iso.org/standard/12100) | Risk assessment/reduction; published edition under revision. |
| S64 | [ISO 11850:2011](https://www.iso.org/standard/51182.html) | General forestry machinery safety; two amendments; replacement draft [ISO/CD 11850](https://www.iso.org/standard/87180.html). |
| S65 | [OSHA 29 CFR 1928.57](https://www.osha.gov/laws-regs/regulations/standardnumber/1928/1928.57) | US agricultural machinery guarding; not an autonomy safety standard; applicability review required. |
| S66 | [ISO 25119-2:2019](https://www.iso.org/standard/78306.html) | Concept phase of agricultural/forestry safety-related control systems; scope reviewed. |
| S67 | [Lang2Lift, 2025](https://arxiv.org/abs/2508.15427) | Outdoor forklift language-guided perception and pose estimation; preprint, not safety validation. |
| S68 | [Semberg et al., real-time target identification and log grasping, 2024](https://doi.org/10.14214/sf.23062) | Full-size forwarder stereo-camera boom feedback; specific experiment. |
| S69 | [GIANTS FS25 modding reference, community](https://github.com/Cypris2010/FS25_Modding_Referenz/blob/main/FS25_LUA_REFERENZ.md) | Secondary API inventory; verify each statement against GDN and actual build. |

| S70 | [GIANTS FillUnit script v1.20.0.0](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=672&version=script) | Documented fill type, fill level, capacity, free capacity and access/mass checks; actual mod runtime untested. |
| S71 | [GIANTS SplineVehicle script v1.20.0.0](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=799&version=engine) | Spline-bound vehicles including train; command authority untested. |
| S72 | [GIANTS TreePlanter script v1.20.0.0](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=813&version=engine) | Example override of fill-unit behavior for mounted sapling pallet; actual runtime untested. |
| S73 | [Iowa State Extension, Estimating the Field Capacity of Farm Machines, updated 2026](https://www.extension.iastate.edu/AGDM/crops/html/a3-24.html) | Field capacity and machinery efficiency reference; regional typical figures not universal constants. |

| S74 | [GIANTS steering assist and AI workers](https://www.farming-simulator.com/newsArticle.php?news_id=573) | Native FS25 field guidance/worker UI; actual control integration untested. |
| S75 | [Courseplay GPS Extension](https://www.farming-simulator.com/mod.php?mod_id=344901) | Official ModHub listing describes following CP courses; field-only, released Apr 2026. |
| S76 | [Follow Me](https://farming-simulator.com/mod.php?mod_id=312054&title=fs2025) | ModHub listing describes leader/follower operation; single-player, no backward follow. |
| S77 | [Adamides and Edan, Human–robot collaboration systems in agricultural tasks, 2023](https://doi.org/10.1016/j.compag.2022.107541) | Review, ergonomics/awareness/safety/productivity; human-in-loop research directions. |
| S78 | [Human–Robot Collaboration in Modern Agriculture, 2024](https://doi.org/10.1002/aisy.202300823) | Review of collaborative agricultural systems; abstract examined. |
| S79 | [Impact of two adjustable-autonomy models on scalability of single-human/multiple-robot teams](https://pubmed.ncbi.nlm.nih.gov/22235531/) | Controlled exploration experiments; not agricultural or FS25 validation. |
| S80 | [Groot et al., Multi-objective optimization and design of farming systems, 2012](https://doi.org/10.1016/j.agsy.2012.03.012) | FarmDESIGN bioeconomic modeling/Pareto optimization. |
| S81 | [USDA ARS Integrated Farm System Model](https://www.ars.usda.gov/research/software/download/?softwareid=5) | Process-based crop, beef and dairy model; official software description updated Sep 2026; redistribution unreviewed. |
| S82 | [Bellingeri et al., optimal allocation of nutritional resources in a dairy herd, 2020](https://doi.org/10.3168/jds.2020-18157) | Joint crop/feed linear programming with data from 29 Italian herds; applicability limited. |
| S83 | [Benini et al., sustainable crop planning and rotation, 2025](https://doi.org/10.1016/j.omega.2025.103320) | Arc-flow ILP, special-case dynamic programming and column-generation matheuristic. |
| S84 | [GIANTS FS25 press centre](https://press.giants-software.com/category/fs25) | Official Highlands Fishing launch 4 Nov 2025, boats, fish and aquaculture; Beans & Alpacas announcement and official content catalogue; mechanics require probes. |
| S85 | [GIANTS banana cultivation preview](https://www.farming-simulator.com/newsArticle.php?news_id=700) | 25 Aug 2026; dedicated layout, rows, rail and washing stations described. |
| S86 | [Agri-Drone S-Series](https://www.farming-simulator.com/mod.php?mod_id=376311&title=fs2025) | ModHub v1.0.0.0, 16 Nov 2026; single-player; manual/auto spray and battery logistics claimed; untested. |
| S87 | [Huang et al., autonomous assignment/coverage for multiple spraying UAVs, 2023](https://doi.org/10.1016/j.compag.2023.108128) | SQP approach, simulation and actual flight experiments; geometry/assumptions specific to study. |
| S88 | [Production Supply Manager](https://www.farming-simulator.com/mod.php?mod_id=370621&title=fs2025) | ModHub listing includes direct virtual stock transfers, recipes and purchases; UI/forecast baseline, not physical logistics implementation. |
| S89 | [Distribution Redux](https://www.farming-simulator.com/mod.php?mod_id=365583&title=fs2025) | Demand-based virtual transfers and storage; incompatible with physical-only operations unless observed as external actions. |
| S90 | [Feed the fish: aquaculture feeder review, 2025](https://doi.org/10.1111/jwas.70016) | Automatic/demand feeder designs by facility, species and life stages; no FS calibration. |
| S91 | [Animal Planner](https://www.farming-simulator.com/mod.php?mod_id=368672&title=fs2025) | ModHub description of husbandry forecasts and optional direct transfers; compare read-only features. |
| S92 | [GIANTS, Regarding Mods, 24 Aug 2026](https://www.farming-simulator.com/newsArticle.php?news_id=705) | Free access required; donations voluntary; verify full distribution terms separately. |
| S93 | [Robotics in Precision Agriculture: Task-, Platform-, and Evaluation-Oriented Review, 2026](https://doi.org/10.3390/robotics15040081) | Cross-domain survey including UGV, UAV, gantry and hybrid robots; evaluate by tasks and experimental conditions. |
| S94 | [Human–Robot Interaction in Agriculture: A Systematic Review, 2023](https://pubmed.ncbi.nlm.nih.gov/37571559/) | Agricultural HRI synthesis; no claim of safe deployment. |
| S95 | [GIANTS official ModHub product catalogue](https://www.farming-simulator.com/mods.php?org_id=8&title=fs2025) | Expansions, packs, free official content; not a full asset inventory. |

## Source-file pointers for audit

AutoDrive pinned [SortedQueue](https://github.com/Stephan-S/FS25_AutoDrive/blob/8fc6741a4e5c4cd6dca1104076de124280355563/scripts/Utils/SortedQueue.lua), [PathFinderModule](https://github.com/Stephan-S/FS25_AutoDrive/blob/8fc6741a4e5c4cd6dca1104076de124280355563/scripts/Modules/PathFinderModule.lua#L2579), [Scheduler](https://github.com/Stephan-S/FS25_AutoDrive/blob/8fc6741a4e5c4cd6dca1104076de124280355563/scripts/Manager/Scheduler.lua), [HarvestManager](https://github.com/Stephan-S/FS25_AutoDrive/blob/8fc6741a4e5c4cd6dca1104076de124280355563/scripts/Manager/HarvestManager.lua#L301), [CollisionDetectionModule](https://github.com/Stephan-S/FS25_AutoDrive/blob/8fc6741a4e5c4cd6dca1104076de124280355563/scripts/Modules/CollisionDetectionModule.lua), [ExternalInterface](https://github.com/Stephan-S/FS25_AutoDrive/blob/8fc6741a4e5c4cd6dca1104076de124280355563/scripts/ExternalInterface.lua).

Further candidate sources, not audited: ISO standards outside the listed abstracts, Open-RMF, Nav2 Smac, llama.cpp, ONNX Runtime, ROS 2 real-time docs, APSIM, DSSAT, WOFOST/PCSE, AquaCrop, Terranimo, SoilFlex, ASABE, national agricultural safety bodies. Record each exact source before using it as evidence.

## Phase III sources — runtime evidence and cross-domain operations research

| ID | Source | Evidence / limitations |
|---|---|---|
| S96 | [GDN downloads](https://gdn.giants-software.com/downloads.php) | TestRunner 0.9.24 listed for FS25 1.25.1+ on Windows, 2026-11-03. Not runtime validation. |
| S97 | [FS25 AIAutomaticSteering and specialization index](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=616&version=script) | v1.20 class index and selected steering methods. |
| S98 | [FS25 LUADOC index](https://gdn.giants-software.com/documentation_scripting_fs25.php) | Version and domain index; not all class methods reviewed. |
| S99 | [FS25 VehicleSystem](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=91&class=897&version=engine) | Vehicle management and development function list. |
| S100 | [FS25 SpecializationManager](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=77&class=613&version=script) | Registry and lookup. |
| S101 | [FS25 Enterable](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=661&version=script) | Selected source methods: input and controller state, attached vehicle traversal, client-only entry check. |
| S102 | [FS25 AIDrivable](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=619&version=engine) | AI geometry/readiness/job function list. |
| S103 | [FS25 Dischargeable](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=657&version=script) | Selected implementation: accepted quantity and conversion, trigger-based state. |
| S104 | [FS25 UnloadTrigger](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=129&version=script) | Accepted fill and type conversion. |
| S105 | [FS25 WorkArea](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=832&version=script) | Typed work area/processing/access function list. |
| S106 | [FS25 Shovel](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=793&version=engine) | Pickup/discharge function list. |
| S107 | [FS25 Mountable](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=699&version=engine) | Selected dynamic mount and root/cargo methods. |
| S108 | [FS25 ProductionChainManager](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=58&class=554&version=script) | Production/factory enumerations by farm. |
| S109 | [FS25 ProductionPoint](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=102&version=script) | Recipe I/O and synchronization surface, partial review. |
| S110 | [FS25 PlaceableHusbandryMeadow](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=736&version=engine) | Meadow food and fruit type state. |
| S111 | [FS25 IKChains](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=686&version=script) | Class confirmed; detailed callable interface pending. |
| S112 | [FS25 PlaceableConstructible](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=718&version=script) | Class confirmed; detailed callable interface pending. |
| S113 | [FS25 PlaceableHusbandryFood](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=734&version=script) | Class confirmed; detailed callable interface pending. |
| S114 | [FS25 PlaceableObjectStorage](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=751&version=script) | Class confirmed; detailed callable interface pending. |
| S115 | [FS25 PlaceableTrainSystem](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=765&version=script) | Class confirmed; detailed callable interface pending. |
| S116 | [FS25 PlaceableWeatherStation](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=772&version=script) | Class confirmed; detailed callable interface pending. |
| S117 | [Open-RMF Core Overview](https://osrf.github.io/ros2multirobotbook/rmf-core.html) | Traffic schedule, negotiation, heterogeneous adapters; not a field robotics deployment. |
| S118 | [Gerkey and Mataric, MRTA taxonomy, 2004](https://doi.org/10.1177/0278364904045564) | Abstract; task allocation formal classification. |
| S119 | [Korsah et al., comprehensive MRTA taxonomy, 2013](https://doi.org/10.1177/0278364913496484) | Abstract; interrelated utility and constraints. |
| S120 | [Morris et al., Dynamic Control of Plans with Temporal Uncertainty, 2001](https://ijcai.org/proceedings/2001/69) | Abstract and introduction; dynamic controllability. |
| S121 | [Cheng et al., STNU with sensing timepoints, 2026](https://doi.org/10.1016/j.eswa.2025.130009) | Abstract; theoretical and synthetic validation. |
| S122 | [Garrett et al., PDDLStream, 2020](https://ojs.aaai.org/index.php/ICAPS/article/view/6739) | Abstract and introductory method; TAMP samplers, simulation/real experiments. |
| S123 | [Modeling and deadlock avoidance of manufacturing systems with multiple AGVs, 2005](https://doi.org/10.1109/TSMCB.2005.850141) | Abstract; coupled manufacturing and transportation resource models. |
| S124 | [Turner et al., farm-scale grain transportation DES, 2019](https://doi.org/10.1016/j.compag.2019.105040) | Abstract and selected introduction; three measured scenarios, 18 days, stochastic inputs. |
| S125 | [Berruto and Saunders, Australian grain harvest logistics, 2008](https://doi.org/10.13031/2013.24977) | Abstract; field trial-informed DES, conditional reported benefits. |
| S126 | [Senzaki et al., heterogeneous multiday machine dispatch, 2026](https://doi.org/10.3233/FAIA260911) | Abstract, 23 Oct 2026; route-first and cluster-first heuristics. |
| S127 | [Rivera Palma et al., agricultural robot/machinery scheduling review, 2024](https://doi.org/10.13031/aim.202400944) | Conference abstract; scheduling and validation taxonomy. |
| S128 | [Laurent et al., Flatland Competition 2020, 2021](https://proceedings.mlr.press/v133/laurent21a.html) | Competition article, abstract via author-hosted version; discrete rail benchmark, not FS runtime evidence. |
| S129 | [Variable autonomy in mobile manipulators mini-review, 2025](https://doi.org/10.3389/frobt.2025.1540476) | Selected literature review text; distinguish shared control and mode transition. |

S97/S98 complement S04 (same documentation family, different classes). S103/S104 complement S70, not independent empirical evidence. S118/S119 retain distinct contributions in one MRTA family. S122 is primary method research complementary to TAMP review S41. No new source is presented as game-runtime proof.

| ID | Source | Evidence / limitations |
|---|---|---|
| S130 | [GIANTS, professional aquaculture gameplay](https://www.farming-simulator.com/newsArticle.php?campaignIndex=13&country=ro&lang=en&news_id=643) | Official game workflow: feed production, juvenile boxes, forklifts/cranes, cargo vessels, offshore growth and boxed output; no callable DLC API established. Complements S84. |
| S131 | [GIANTS, casual fishing gameplay](https://www.farming-simulator.com/newsArticle.php?country=ch&lang=en&news_id=637) | Official player mini-game; not an automation API. Preserve leisure as player-controlled. Complements S84. |
| S132 | [GIANTS, Emergency Pack](https://www.farming-simulator.com/dlc-detail.php?dlc_id=fs25emergency), [release announcement](https://www.farming-simulator.com/newsArticle.php?country=se&lang=en&news_id=690) | Official emergency scenarios, vehicles, tools and multiplayer roles; not an automation API. Model response logistics and opt-in gameplay only, not real emergency response instruction. |
| S133 | [Battery Modpack](https://www.farming-simulator.com/mod.php?mod_id=372175&title=fs2025) | Author-described vehicle battery state, workshop charging and jump-start interaction; optional compatibility candidate, no tested API. |

S86 rechecked: author describes physical swappable battery packs, recharge/return, and single-player limitation. S128 proceedings link independently confirmed. These are supporting entries in existing evidence families, not 133 independent studies.

## Phase IV — motion, machine dynamics and calibration (2026-11-29)

Entries are screened public HTML documentation, publication metadata/abstracts or selected article text; not a systematic full-text review. Same documentation or implementation family is grouped, not counted as independent validation. No proprietary code or datasets redistributed. Some publisher metadata describes 2027 issue dates; those records were not promoted in this dated release.

| ID | Source | Evidence / limitations |
|---|---|---|
| S134 | [GIANTS Wheel](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=93&class=902&version=script) | Selected methods and class; wheel shape width and mass; runtime permissions not confirmed. |
| S135 | [GIANTS WheelPhysics](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=93&class=909&version=script) | Selected source: contact load, terrain flags, friction, sink, wheel speed smoothing and clamped slip; units and actual update cadence require runtime test. |
| S136 | [GIANTS Vehicle](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=91&class=888&version=script) | Selected source: component mass, overall CoM, speed limits; base mass method is overridden by specializations. |
| S137 | [GIANTS VehicleMotor](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=91&class=896&version=script) | Selected gear selection and load estimation code, not a complete engine physics model. |
| S138 | [GIANTS ArticulatedAxis](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=627&version=script) | Curvature/rotTime mapping and articulated-axis configuration; measure sign convention and units. |
| S139 | [GIANTS Attachable](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=628&version=script) | Attachment geometry, configuration, post-attach and stream functions; topology change evidence. |
| S140 | [GIANTS AttacherJoints](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=630&version=script) | Recursive mass override and separate hard-attachment component-mass behavior; potential double-counting requires reconciliation. |
| S141 | [GIANTS AttacherJointControl](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=629&version=script) | Analog joint input and height control interface candidates. |
| S142 | [GIANTS Cylindered](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=654&version=script) | Class and implementation available; candidate moving-tool interface, not proof of generic automation. |
| S143 | [GIANTS Motorized](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=698&version=script) | Class confirmed; method-level actuator permissions and consumption probes pending. |
| S144 | [GIANTS ShipSystem](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=74&class=604&version=script) | Public class shows spline and crossing-node containers; NOT evidence of full DLC ship control. |
| S145 | [DynamicDrive Pro](https://www.farming-simulator.com/mod.php?mod_id=352451) | ModHub author-described changes to traction, acceleration, braking, terrain and steering; no verified API or efficacy. |
| S146 | [Tractor Terrain Dynamics](https://www.farming-simulator.com/mod.php?mod_id=369531) | Author-described moisture/slip and synchronized state; overlaps base and other mods; test installed. |
| S147 | [Real Mud](https://www.farming-simulator.com/mod.php?mod_id=359791) | Author-described wetness and sinking; compatibility and physics effectiveness untested. |
| S148 | [Unlimited Weight](https://www.farming-simulator.com/mod.php?mod_id=343878) | Author claims capped game mass and uncapped overload mass behavior; test against baseline, not proof that base game mass always capped. |
| S149 | [Variable Tire Pressure](https://www.farming-simulator.com/mod.php?mod_id=347991&title=fs2025) | Supports configured vehicles and XML extension; physical vs visual effect must be measured. |
| S150 | [Split Brakes](https://www.farming-simulator.com/mod.php?mod_id=324019) | Author-described independent rear brakes; capability candidate, not mandatory. |
| S151 | [Additional Inputs](https://www.farming-simulator.com/mod.php?mod_id=346446&title=fs2025) | Discrete input bindings for real hardware controls; coexistence with FAE assist modes to test. |
| S152 | [High-Speed Adaptive Nonlinear Predictive Control for Autonomous Tractor Navigation, 2013](https://doi.org/10.3182/20130327-3-JP-3017.00032) | Abstract: MHE/MPC, online slip and field experiments; runtime reported for specific implementation/hardware. |
| S153 | [Lyu et al., Adaptive sideslip angle fusion estimation, 2026](https://doi.org/10.1016/j.compag.2026.111990) | Abstract/highlights: EKF/Luenberger fusion and steering feedback; selected field data, not reproduced. |
| S154 | [Yao et al., Feedforward MPC for tractors in paddy fields, 2026](https://doi.org/10.1016/j.inpa.2026.08.010) | Abstract, online August 2026; simulation and field tests, comparison with PPC/LQR. |
| S155 | [Trajectory Tracking Control of an Agricultural Tracked Vehicle Based on NMPC, 2026](https://doi.org/10.3390/agriculture16070816) | Abstract and selected conclusions: posture, slip estimation, curvature feedforward, varying loads. |
| S156 | [Han et al., Traction and lateral stability control during plowing, 2025](https://doi.org/10.1016/j.compag.2025.110810) | Abstract: joint throttle/depth control, slip-state detection; reported field comparison. |
| S157 | [Yang et al., Articulated vehicle rollover detection, 2023 online](https://doi.org/10.1177/09596518231196901) | Abstract: loader stability indicator accounts for load, CoM, slope and roll dynamics; not a general safe limit. |
| S158 | [Review of soil modeling for tire/tool interaction, 2024](https://doi.org/10.1016/j.jterra.2023.09.003) | Abstract: constitutive models and numerical methods; empirical vs numerical tradeoffs. |
| S159 | [Model Parameter Extraction From Contact Geometry and Compliance in Tire–Soil Interaction](https://doi.org/10.1115/1.4066719) | Selected theory section: Bekker pressure–sinkage and Janosi–Hanamoto shear; parameters must be characterized. |
| S160 | [Chrono SCM Terrain, v9.0.0 API](https://api.projectchrono.org/9.0.0/classchrono_1_1vehicle_1_1_s_c_m_terrain.html) | Model parameter interface, complements S18, use offline reference rather than replacing GIANTS physics. |
| S161 | [Schjønning et al., Rules of thumb for minimizing subsoil compaction, 2012](https://doi.org/10.1111/j.1475-2743.2012.00411.x) | Abstract: wheel load and inflation pressure affect stress at different depths; domain-specific empirical screening, not a universal limit. |
| S162 | [DLG PowerMix](https://www.dlg.org/en/tests/agricultural-technology-and-farm-inputs/dlg-powermix) | Official 14 load-cycle test framework and report catalog; comparative reference for real-world efficiency, no game fit performed. |
| S163 | [Nebraska Tractor Test Laboratory reports](https://tractortestlab.unl.edu/test-reports/), [official laboratory overview](https://tractortestlab.unl.edu/) | Tractor testing and public report index; no individual report imported. |
| S164 | [Kocher et al., Fuel Consumption Models for Tractor Test Reports](https://digitalcommons.unl.edu/biosysengfacpub/490/) | Abstract: five models compared using eight tractors, partial drawbar loads and gear/speed variation. |
| S165 | [Lynch and Park, Modern Robotics numerical IK](https://modernrobotics.northwestern.edu/nu-gm-book-resource/6-2-numerical-inverse-kinematics-part-1-of-2/), [SE(3) continuation](https://modernrobotics.northwestern.edu/nu-gm-book-resource/6-2-numerical-inverse-kinematics-part-2-of-2/) | Primary textbook companion; Newton-based inverse kinematics; joint bounds and collision handling need additional methods. |
| S166 | [Fossen, Marine Systems Simulator](https://www.fossen.biz/MSS/) | Marine craft model/control reference examples incl. LOS/ILOS, disturbance and positioning; not an FS25 API. |
| S167 | [Mellinger and Kumar, Minimum snap trajectory generation and control for quadrotors, 2011](https://doi.org/10.1109/ICRA.2011.5980409) | Abstract: smooth constrained trajectory generation; quadrotor dynamics not verified in FS25. |
| S168 | [Nanavati et al., Generalized data-driven optimal path planning for uniform UAV spray coverage, 2023](https://doi.org/10.1007/s11119-023-09999-3) | Abstract: uniformity-based coverage objective; distinct from geometric completeness. |
| S169 | [OSQP documentation](https://osqp.org/docs/), [solver settings](https://osqp.org/docs/interfaces/solver_settings.html) | Convex QP reference, warm starts and Rust interface, Apache-2.0 documented; no benchmark on FAE. |
| S170 | [Terrasentia dataset](https://github.com/jrcuaranv/terrasentia-dataset) | Seasonal agricultural stereo, GPS, IMU and encoders; useful sensor validation candidate, not full vehicle-system identification. |
| S171 | [Rosario v2 dataset](https://cifasis.github.io/rosariov2/), [distribution mirror](https://huggingface.co/datasets/cifasis-conicet/rosariov2) | Ground robot soybean field data, independent pose reference; mirror describes CC BY 4.0, verify full terms. |
| S172 | [ALIW-farm dataset](https://doi.org/10.17632/cyzj2bd9n2.1) | 2026 multi-sensor agricultural environments; repository describes CC BY 4.0; no data downloaded. |

S134–S144 extend the S98 documentation family; S111 IKChains already exists, so no duplicate entry. S160 refines S18; S162–S164 form related but distinct test/fit evidence. S152–S157 supplement S14/S15/S47/S50; S166–S168 are cross-domain model references. S170–S172 complement S56 FieldSAFE, which remains the obstacle-detection baseline. No model or mod has been installed or benchmarked in the game.

## Phase V — agronomy, biological resources, production and farm economics

Screened public HTML and abstracts on 2026-11-29. Earlier S08, S57, S58, S73, S80–S83, S88–S91 and S109 are reused rather than given duplicate IDs. Group related documentation and implementations as source families. No downloaded datasets, full-text standards, licensed code or game assets included. No field/model validation performed.

| ID | Source | Evidence / limitations |
|---|---|---|
| S173 | [FAO AquaCrop calculation scheme](https://www.fao.org/aquacrop/overview/calculation-scheme/en), [software](https://www.fao.org/aquacrop/software/) | Daily canopy, transpiration, biomass and yield calculation; version 7.3 advertised; complements S57, not independent validation. |
| S174 | [FAO Irrigation and Drainage Paper 56, crop ET](https://www.fao.org/4/X0490E/x0490e0a.htm) | Reference ET and crop coefficient approach; use correct crop/stress/weather basis, not a blanket irrigation prescription. |
| S175 | [AquaCrop-OSPy](https://github.com/aquacropos/aquacrop), [AquaCrop-OS paper](https://doi.org/10.1016/j.agwat.2016.11.015) | Reference implementations; OSPy README describes missing fertility/salinity stress, weeds and perennial routines relative to official model; pin version and license. |
| S176 | [PCSE model catalog](https://pcse.readthedocs.io/en/develop/available_models.html), [WUR WOFOST](https://www.wur.nl/en/research/products-services/wofost-world-food-studies) | Phenology, water-limited and water/N-limited WOFOST, LINGRA grass and onion model; not all crops covered. |
| S177 | [DSSAT model use](https://dssat.net/models-overview/how-to-use-the-model/), [DSSAT home](https://dssat.net/) | Rotation, soil initialization, weather distributions and economic uncertainty; v4.8.6 advertised, code/data rights separate. |
| S178 | [APSIM registration and licensing](https://registration.apsim.info/?product=APSIM+Next+Generation&version=2026.01.7969.0) | Free education/public-good research terms vs fee for revenue activity; terms require review before distribution or funded use. |
| S179 | [Rothamsted Carbon Model](https://www.rothamsted.ac.uk/rothamsted-carbon-model-rothc) | Monthly organic carbon pools in non-waterlogged topsoil; Apache-2.0 code advertised, parameter applicability and citation conditions review. |
| S180 | [Rothamsted landscape and analytical models](https://www.rothamsted.ac.uk/facilities-and-resources/models-and-analytical-tools) | Interacting water, nutrients, crops, weeds, livestock, erosion and spatial transport; not a ready FS25 integration. |
| S181 | [AgMIP framework and crop model intercomparisons](https://pmc.ncbi.nlm.nih.gov/articles/PMC6417889/) | Protocol-based calibration and intercomparison across climates/sites; avoid assuming a single model is truth. |
| S182 | [Mudare et al., Crop rotations synergize yield, nutrition, and revenue, 2025](https://doi.org/10.1038/s41467-025-64567-9) | Meta-analysis: 3,663 paired observations, 738 field experiments; heterogeneous results, not universal coefficients. |
| S183 | [Long-term agricultural diversification, second-order meta-analysis, 2026](https://doi.org/10.1038/s41467-025-67757-7) | Long-term economic/ecological effects, no significant aggregate yield effect in this synthesis; scope differs from S182. |
| S184 | [OECD nutrient balance](https://www.oecd.org/en/data/indicators/nutrient-balance.html) | Input/output boundary and nutrient surplus/deficit indicator; not a plot nutrient dynamics model or legal limit. |
| S185 | [ISRIC SoilGrids](https://isric.org/explore/soilgrids/), [layer documentation](https://docs.isric.org/globaldata/soilgrids/SoilGrids_faqs_01.html) | 250 m global soil-property predictions with depths and uncertainty, CC-BY 4.0 data advertised; insufficient to infer within-field detail. |
| S186 | [European Commission integrated pest management](https://food.ec.europa.eu/plants/pesticides/sustainable-use-pesticides/integrated-pest-management-ipm_en) | Monitoring and region/crop-specific thresholds, priority for satisfactory nonchemical methods; real-world legal/qualified assessment separate. |
| S187 | [JRC crop monitoring and yield forecasting](https://joint-research-centre.ec.europa.eu/scientific-activities/crop-monitoring-and-yield-forecasting_en) | MARS agricultural weather, regional forecasts and remote sensing; not parcel ground truth or FS weather. |
| S188 | [Crop Rotation ModHub](https://www.farming-simulator.com/mod.php?mod_id=347316&title=fs2025) | Crop history and cover crops affect yield; PF-related fixes advertised; source/runtime review pending. Distinct from S58. |
| S189 | [Moisture System ModHub](https://farming-simulator.com/mod.php?mod_id=354130), [repository](https://github.com/sprkem/FS25_MoistureSystem) | Author describes harvest moisture, crop quality, drying, decay, tedding; v2.0.0.11, 17 Nov 2026; incompatibility with NonStopCrop/RealisticWeather explicitly listed. |
| S190 | [Animal Food Calculator ModHub](https://www.farming-simulator.com/mod.php?mod_id=338159&title=fs2025) | Forecast and optional changes to food/water/straw, outputs, prices, capacities and shearing periods; discover settings, not just presence. |
| S191 | [Enhanced Animal System ModHub](https://www.farming-simulator.com/mod.php?mod_id=333555&title=fs2025) | Reproduction, lactation, aging/health and custom animal definitions described; compatibility test needed. |
| S192 | [Dynamic Husbandry Capacity](https://www.farming-simulator.com/mod.php?mod_id=342230&title=fs2025) | Author-described storage scaling with maximum animal count; potential conflict with AFC capacity mode. |
| S193 | [GIANTS FruitTypeManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=38&class=411&version=engine) | Named crop categories/types, default and map-specific loading; do not persist unstable indexes; runtime verification required. |
| S194 | [FAO/INRAE/CIRAD/AFZ Feedipedia](https://feedipedia.fao.org/about) | Global feed composition and usage reference; actual ingredient analyses, species-specific needs and reuse rights required. |
| S195 | [Farm-scale models in fish aquaculture: overview, 2022](https://doi.org/10.1111/raq.12695) | Review distinguishes empirical growth, bioenergetics, DEB and nutritional models; differing data and scope. |
| S196 | [Nutritional bioenergetic model for farmed fish, 2025](https://pubmed.ncbi.nlm.nih.gov/40757208/) | Rainbow trout validation; growth predictions stronger than oxygen/ammonia; not automatically other fish or game. |
| S197 | [Landsberg & Waring 3-PG, 1997](https://doi.org/10.1016/S0378-1127(97)00026-1), [r3PG, 2020](https://doi.org/10.1111/2041-210X.13474), [package](https://cran.r-project.org/web/packages/r3PG/index.html) | Stand growth model and mixed-species implementation; GPL-3 wrapper; site/species calibration needed. |
| S198 | [USDA Forest Vegetation Simulator](https://github.com/USDAForestService/ForestVegetationSimulator) | Individual-tree distance-independent regional growth models; geographic variants, not transferable without calibration. |
| S199 | [Batstone et al., Anaerobic Digestion Model No. 1, 2002](https://pubmed.ncbi.nlm.nih.gov/12188579/) | Process-level anaerobic digestion reference; use as later research baseline, not plant operation guidance. |
| S200 | [FAO grain storage/drying principles](https://www.fao.org/4/t1838e/t1838e0u.htm), [University of Kentucky grain storage systems](https://bae.mgcafe.uky.edu/extension/grain-storage-systems) | Moisture equilibrium, temperature/humidity and drying; material-specific inputs, not a storage safety guarantee. |
| S201 | [Iowa State estimating farm machinery costs, 2026](https://www.extension.iastate.edu/Agdm/crops/html/a3-29.html) | Ownership and operating cost reference; local estimates not FS parameters. |
| S202 | [Farm program planning with time series and stochastic optimization, 2007](https://doi.org/10.1016/j.agsy.2007.03.007) | Four German cash-crop farm cases and risk constraints; historical case evidence, not a universal economic policy. |
| S203 | [Basic Production-Pack ModHub](https://www.farming-simulator.com/mod.php?mod_id=338629&title=fs2025) | Additional fertilizer, seed, feed, separator and compost recipes; avoid hardcoding native materials. |
| S204 | [Reduced Organic Fertilizer Usage ModHub](https://www.farming-simulator.com/mod.php?mod_id=367543) | Author-described adjustable consumption and PF compatibility; distinguish dose, applied nutrient and inventory withdrawal. |
| S205 | [Animal Package Vanilla Edition](https://www.farming-simulator.com/mod.php?mod_id=333997&title=fs2025) | Additional variants and growth visuals; changelog mentions consumption adjustment despite cosmetic description; save migration warning, test rather than assume. |
| S206 | [KTBL Kalkulationsdaten catalogue (DBIS)](https://dbis.ur.de/FHOS/resources/8640) | Identifies German machinery, field operations, buildings, storage, energy and livestock cost tools; individual datasets and licensing not reviewed. |

## Phase VI — mapping, robust geometry and routing

Rechecked S04 (AISystem), S12/S34 (Fields2Cover), S31 (ADAPT), S11 (guidance tracks), S35 (headlands), S36 (Hybrid A*), S37 (D* Lite), S38 (two-trailer), S39 (CCBS), S40 (PIBT), S49 (Nav2 Smac), S71 (rail), S117 (RMF) and S144 (ship). Keep existing identifiers and link related publications rather than count them as independent algorithm families. The new sources below are documentary or abstract-level evidence unless explicitly stated otherwise; no downloads of papers or proprietary map data redistributed.

| ID | Source | What it establishes / limitation |
|---|---|---|
| S207 | [GIANTS PlaceableAI, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=706&version=script) | Source: placement/delete, obstacle state, spline and update area lifecycle; not a guarantee all mods emit suitable events. |
| S208 | [GIANTS getSplinePosition, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=26&function=791&version=engine), [closest-point function](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=26&function=771&version=engine) | Documented 3D spline sampling and closest-point API; parameterization and actual game access need probes. |
| S209 | [GIANTS FarmlandManager, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=25&class=214&version=script) | Source: ownership/access queries, map raster transform; do not equate ownership with cultivated extent. |
| S210 | [GIANTS FieldManager, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=17&class=183&version=script) | Source: fields, farmland linkage, ground-state queries, saved state; not a complete runtime API for arbitrary custom field polygons. |
| S211 | [GIANTS PlaceableLeveling, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=745&version=script) | Source: deformation areas, callbacks and blocking-map effects. Observe committed operations, not preview. |
| S212 | [GIANTS PlaceableRiceField, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=756&version=engine) | Source: polygon and terrain deformation used for rice infrastructure; not generalized flood dynamics. |
| S213 | [GIANTS AbstractFieldMission, v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=35&class=403&version=script) | Source: mission-specific access/completion and map; distinguish contracts from owned fields. |
| S214 | [Courseplay FS25 custom fields](https://courseplay.github.io/CourseplayHelpFS25/10_page_CP_help_page_customField_title/) | Manual drawing and recording, editing; real existing functionality to preserve/import. |
| S215 | [Courseplay generator basics](https://courseplay.github.io/CourseplayHelpFS25/id/03_page_CP_help_page_courseGeneratorBasic_title/), [expert settings](https://courseplay.github.io/CourseplayHelpFS25/07_page_CP_help_page_courseGeneratorExpert_title/) | Work widths, margins, headlands, multiple tools, curved rows; compare settings/coverage fairly. |
| S216 | [AD Flyover Editor](https://github.com/huskermcdoogle/FS25_ADFlyoverEditor) | Public README: overhead editing, undo, junction tools, currently described single-player; license and code audit pending. |
| S217 | [Mier et al., Fields2Benchmark, 2025](https://doi.org/10.1016/j.atech.2025.101156) | Abstract: 350 real fields, 16 algorithms, 8 objectives, decomposed planning and refill needs; benchmark data/code/license not yet acquired. Related to S12/S34, not another independent engine. |
| S218 | [Choset, Coverage of Known Spaces, 2000](https://doi.org/10.1023/A%3A1008958800904) | Exact cellular decomposition for coverage; formal completeness under paper assumptions, not all implements. 1997 conference antecedent not counted separately. |
| S219 | [Shewchuk, robust geometric predicates, 1997](https://doi.org/10.1007/pl00009321), [author notes](https://www.cs.cmu.edu/~quake/robust.html) | Adaptive exact-sign orientation/incircle; predicates alone do not ensure robust polygon overlay. |
| S220 | [GeoRust robust](https://github.com/georust/robust) | Rust port of S219; dual MIT/Apache-2.0 per repository, audit pinned implementation. |
| S221 | [GeoRust geo](https://docs.rs/geo/latest/geo/) | Planar geometry, topology, clipping, buffering, projection integration; pin and test versions. |
| S222 | [rstar](https://docs.rs/rstar/latest/rstar/struct.RTree.html) | Spatial indexing, bulk loading; overlapping envelopes can degrade search; moving object updates need remove/reinsert or alternative index. |
| S223 | [GEOS OverlayNG](https://libgeos.org/doxygen/classgeos_1_1operation_1_1overlayng_1_1OverlayNG.html) | Explicit precision model, robust fixed-precision overlay within stated constraints; useful offline differential oracle; license/dependency review. |
| S224 | [Lanelet2 official resources](https://kit-mrt.github.io/lanelet2-website/official/) | Semantic map primitives, traffic-rule-aware routing and projections, BSD-3 per official resource. Reference, not mandatory ROS dependency. |
| S225 | [Dibbelt et al., Customizable Contraction Hierarchies, 2016](https://doi.org/10.1145/2886843) | Separates topology preprocessing, cost customization and query. Evaluate amortized cost, not just query latency. |
| S226 | [Buchhold et al., CCH with turn costs, 2020](https://doi.org/10.4230/OASIcs.ATMOS.2020.9) | Edge-based and compact turn representations; preprocessing and customization trade-offs. |
| S227 | [Pivtoraiko et al., state lattices, 2009](https://doi.org/10.1002/rob.20285) | Dynamically feasible primitive connections under model constraints, search in discretized state; actual vehicle feasibility separately validated. |
| S228 | [Pivtoraiko and Kelly, graduated-fidelity replanning, 2008](https://publications.ri.cmu.edu/differentially-constrained-motion-replanning-using-state-lattices-with-graduated-fidelity) | Vary planning resolution and reuse search; experiments on prototype rover, not FS25. |
| S229 | [Reeds and Shepp, 1990](https://doi.org/10.2140/pjm.1990.145.367) | Ideal bounded-curvature forward/reverse car path; cannot directly use as multitrailer motion proof. |
| S230 | [Li et al., MAPF for large agents, 2019](https://publications.ri.cmu.edu/multi-agent-path-finding-for-large-agents) | Geometric agent footprints and multi-constraint CBS; discrete model assumptions. |
| S231 | [Prioritized SIPP with continuous-time conflicts, 2022](https://doi.org/10.1109/LRA.2022.3187265) | Precomputed continuous-time conflict intervals, prioritized search and reported simulation; static roadmap/geometry assumptions, not arbitrary trailers. |
| S232 | [Okumura, LaCAM, 2023](https://doi.org/10.1609/AAAI.V37I10.26377) | Efficient graph MAPF search; do not infer continuous-time or large vehicle guarantees. |
| S233 | [Moving AI MAPF benchmark](https://www.movingai.com/benchmarks/mapf.html) | Grid maps, scenarios, benchmark protocol, ODC Attribution data license as stated. Not vehicle physics. |
| S234 | [Nav2 Route Server](https://docs.nav2.org/jazzy/configuration_and_development/configuration_guide/core_servers/route_server/configuring_route_server/) | Documented combination of semantic graph and local free-space planning; extensible edge scoring; independent from S49 local planning role. |
| S235 | [OGC GeoPackage standard](https://www.ogc.org/standards/geopackage/), [specification](https://www.geopackage.org/spec/) | Portable SQLite-based spatial interchange with explicit SRS; not runtime state protocol. |
| S236 | [AgGateway ADAPT release schema changes](https://github.com/AgGateway-ADAPT/Standard/releases) | Complement S31: boundary provenance, WGS84 geometry and GNSS quality metadata in release descriptions. Pin schema and validate transforms; never pretend virtual FS coordinates are real GNSS. |

## Phase VII — CPU-first intelligence, uncertainty and tool use

Access/review: 2026-11-29. Selected papers, publisher abstracts, model cards and runtime documentation; no comprehensive full-text review, model downloads, reproduction of published results or legal approval. S33/S51 retain structured-decoding ownership; S30, prior adaptive-control research and real-world datasets remain relevant. Model cards are vendor evidence; leaderboards and independently held-out FAE tasks are separate evidence.

| ID | Source | Evidence / limitations |
|---|---|---|
| S237 | [Prokhorenkova et al., CatBoost, 2018](https://proceedings.neurips.cc/paper_files/paper/2018/hash/14491b756b3a51daac41c24863285549-Abstract.html) | Ordered boosting/categorical features; candidate for heterogeneous operational tabular data; protect group/time split and leakage independently. |
| S238 | [Ke et al., LightGBM, 2017](https://papers.neurips.cc/paper/2017/hash/6449f44a102fde848669bdd9eb6b76fa-Abstract.html) | Efficient gradient boosting; reported training improvements are not inference or FS25 measurements. |
| S239 | [Romano et al., Conformalized Quantile Regression, 2019](https://arxiv.org/abs/1905.03222) | Adaptive-width prediction intervals under exchangeability; ordinary marginal coverage is not conditional coverage or physical safety. |
| S240 | [Gibbs and Candès, Adaptive Conformal Inference, 2021](https://proceedings.neurips.cc/paper_files/paper/2021/hash/0d441de75945e5acbc865406fc9a2559-Abstract.html) | Online adjustment for time-varying distributions; long-run frequency does not protect an individual trip or abrupt shift. |
| S241 | [Gibbs and Candès, Conformal Inference for Online Prediction with Arbitrary Distribution Shifts, 2024](https://jmlr.org/beta/papers/v25/22-1218.html) | Adaptive local regret with varying step sizes; compare on causal shift tests, no instant guarantees. |
| S242 | [Bifet and Gavaldà, ADWIN, 2007](https://doi.org/10.1137/1.9781611972771.42) | Adaptive windowing for drift detection; evaluate false alarms and detection delay; assumptions and censoring matter. |
| S243 | [Montiel et al., River, 2021](https://jmlr.org/papers/v22/20-1380.html) | Python stream-learning reference library; useful lab baseline, not a required game dependency. |
| S244 | [Argall et al., Survey of robot learning from demonstration, 2009](https://doi.org/10.1016/j.robot.2008.10.024) | Demonstration collection, policy derivation and evaluation taxonomy. |
| S245 | [Ross et al., DAgger, 2011](https://proceedings.mlr.press/v15/ross11a.html) | Sequential covariate shift and expert-labeled induced states; original experiments include video games; only sandboxed interventions proposed. |
| S246 | [Ijspeert et al., Dynamical Movement Primitives, 2013](https://doi.org/10.1162/NECO_a_00393) | Reusable dynamical attractor motion representations; not proof of feasibility or collision freedom. |
| S247 | [Johannink et al., Residual Reinforcement Learning, 2019](https://doi.org/10.1109/ICRA.2019.8794127) | Conventional control with learned residual; contact-rich block assembly, not a general machinery result. |
| S248 | [Levine et al., Offline RL tutorial and review, 2020](https://arxiv.org/abs/2005.01643) | Dataset coverage, extrapolation and offline evaluation challenges. |
| S249 | [Kumar et al., Conservative Q-Learning, 2020](https://proceedings.neurips.cc/paper/2020/hash/0d2b2061826a5df3221116a5085a6052-Abstract.html) | Pessimistic value estimation in offline RL; research candidate only; no deployment assurance. |
| S250 | [van de Ven et al., Learning from demonstration for apple harvesting, 2024](https://doi.org/10.1016/j.compag.2024.109195) | Agricultural manipulation example, trained on at most 100 demonstrations; generalization and specific task limitations. |
| S251 | [Hermann et al., combine throughput observer, 2017](https://doi.org/10.1109/CCTA.2017.8062442) | Grain flow model, speed and feederhouse sensor fusion compensate transport lag; game observation semantics differ. |
| S252 | [Analytical grain flow model, Part II, 2001](https://doi.org/10.1006/jaer.2000.0681) | Internal process delay and throughput dynamics; real-world reference, not a game fill-level formula. |
| S253 | [Arslan, grain flow sensor response, 2008](https://doi.org/10.3390/s8020952) | First-order model and time delay validated for studied sensor data; more evidence in S251/S252. |
| S254 | [Soni et al., tractor fuel consumption prediction, 2024](https://doi.org/10.1080/23311916.2024.2311810) | Compared 18 ML approaches; reported gradient boosting and field results for 8–48 hp range. Neither cloud architecture nor broad applicability assumed. |
| S255 | [Esser et al., FieldPheno4D, 2026](https://doi.org/10.60507/FK2/HYI2DS) | Multi-crop, high-resolution temporal point clouds; repository states CC BY 4.0; large (~38.6 GB) dataset not downloaded, sensing research only. |
| S256 | [Patil et al., BFCL, ICML 2025](https://proceedings.mlr.press/v267/patil25a.html), [leaderboard](https://gorilla.cs.berkeley.edu/leaderboard.html) | Function calling, abstention, serial/parallel/multi-turn evaluation. Leaderboard snapshot shown as April 2026; no cross-harness ranking assumed. |
| S257 | [Debenedetti et al., AgentDojo, NeurIPS 2024](https://proceedings.neurips.cc/paper_files/paper/2024/hash/97091a5177d8dc64b1da8bf3e1f6fb54-Abstract-Datasets_and_Benchmarks_Track.html) | Untrusted tool-output attacks and functional evaluation. Prompt defenses alone are insufficient; isolate authority. |
| S258 | [llama.cpp grammar reference](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md) | GBNF, subset of JSON Schema, grammar performance considerations. Complements S33/S51; syntax does not imply correct action. |
| S259 | [ONNX Runtime threading](https://onnxruntime.ai/docs/performance/tune-performance/threading.html) | CPU intra/inter-op pools, affinity and spinning considerations; measure system contention. |
| S260 | [tract](https://github.com/sonos/tract) | Native Rust inference candidate for compatible ONNX graphs; operator coverage and numerical parity require tests. |
| S261 | [Candle](https://github.com/huggingface/candle) | Rust ML framework candidate; benchmark against smaller specialized evaluators and maintained runtimes. |
| S262 | [Qwen3-0.6B](https://huggingface.co/Qwen/Qwen3-0.6B), [Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B), [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) | Apache-2.0 model-card labels; text-only comparison baselines, exact artifact revision/quantizer/runtime audit pending. |
| S263 | [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B), [Qwen3.5-2B](https://huggingface.co/Qwen/Qwen3.5-2B) | Apache-2.0 labels; vendor BFCL-V4 thinking scores 25.3 and 43.6 respectively, not FAE performance; test text-only deployment and runtime compatibility. |
| S264 | [SmolLM3-3B](https://huggingface.co/HuggingFaceTB/SmolLM3-3B) | Apache-2.0 model card; candidate multilingual instruction model; compare latency, licensing and task accuracy. |
| S265 | [FunctionGemma-270m-it](https://huggingface.co/google/functiongemma-270m-it) | Specialized function-calling model intended for task-specific fine-tuning; vendor demonstrates offline game interface; Gemma terms, not Apache. |
| S266 | [LFM2.5-350M](https://huggingface.co/LiquidAI/LFM2.5-350M), [LFM2.5-1.2B-Instruct](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct) | Small edge model candidates; LFM1.0 terms require specific review, not presumed open-source. |
| S267 | [Granite-4.0-h-1b](https://huggingface.co/ibm-granite/granite-4.0-h-1b), [Granite-4.2-3b](https://huggingface.co/ibm-granite/granite-4.2-3b) | Apache-2.0 labels; alternate architectures and tool-capable 3B candidate. Check exact runtime support. |
| S268 | [xLAM-2-3b-fc-r](https://huggingface.co/Salesforce/xLAM-2-3b-fc-r) | Tool-oriented research comparison; CC BY-NC 4.0 card, excluded from default donation-supported distribution pending legal review. |
| S269 | [GIANTS VS Code extension](https://gdn.giants-software.com/vscode.php) | Lua debug and hot reload documented; development environment only, not an inference integration or production IPC interface. |

## Phase VIII — player agency, multiplayer, creator tools and replay

Access/review: 2026-11-29. Public Lua source documentation, primary publications/abstracts, technical reference material and author-described ModHub/itch.io features. No game binaries, mods, render APIs, controller devices, network sessions or OBS processes tested. S10/S28/S29/S53/S74–76 and S07/S61 are retained; these entries refine their evidence instead of counting them twice. Paper concepts and API descriptions are not proof of FAE performance.

| ID | Source | Evidence / limitations |
|---|---|---|
| S270 | [GIANTS VehicleEnterRequestEvent v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=30&class=374&version=script) | Documented run lines 70–99: object synchronization, existing control check, connection-derived user, owner connection and response. Not complete permission/safety audit; do not imitate force entry. |
| S271 | [GIANTS VehicleEnterResponseEvent v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=30&class=375&version=engine) | Response looks up synchronized object and player before native entry. Native ownership not equivalent to FAE task claim. |
| S272 | [GIANTS PlayerPermissionsEvent](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=93&version=script), [PlayerSetFarm event](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=95&version=script) | Farm permission synchronization and membership changes; query actual supported server permission hooks; do not trust client-provided membership. |
| S273 | [GIANTS PlayerInputComponent](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=69&class=600&version=script) | Owning player and input contexts matter in documented action registration. Not a vehicle-wheel API proof; inspect specific vehicle actions. |
| S274 | [GIANTS engine setCamera](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=2&function=43&version=engine) | Active-camera API; documents create/aim/projection functions in Camera category; does not prove independent concurrent output or exportable render targets. |
| S275 | [GIANTS GuiTopDownCamera](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=43&class=443&version=engine) | Saves previous camera, changes active camera, binds inputs. UI context conflicts/restoration must be tested. |
| S276 | [GIANTS VehicleCamera](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=91&class=891&version=engine), [PlayerCamera](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=69&class=598&version=script) | Active camera selection, collision distance, camera suspension/vehicle updates. No evidence of simultaneous independent game outputs. |
| S277 | [GIANTS multiplayer connection support](https://www.farming-simulator.com/support.php/support.php?articleId=51&categoryId=4&country=se&lang=en) | Matching versions, mods and DLC required where applicable; no guarantees about spectator slots or headless rendering. |
| S278 | [WayPoint GPS](https://www.farming-simulator.com/mod.php?mod_id=365275&title=fs2025) | Road/minimap guidance with multi-waypoint routes. Author warns of map, bridge, ferry and yard limitations. Compare rather than duplicate. |
| S279 | [Farm Operations Dashboard](https://farming-simulator.com/mod.php?mod_id=364188&title=fs2025) | Multiplayer in-game planning/overview with field states, dependencies, weather, contracts, machinery and production. Description only; check actual license and integration hooks. |
| S280 | [GPS Headland Assist](https://www.farming-simulator.com/mod.php?mod_id=360264&title=fs2025) | Native guidance headland segment switches, adjustable angle/connection parameters, manual takeover for steeper transitions. |
| S281 | [Contract Work](https://www.farming-simulator.com/mod.php?mod_id=362150&title=fs2025) | Subcontractor support for cooperation on standard game contracts. Cross-farm authority and payments still need runtime verification. |
| S282 | [Real GPS](https://www.farming-simulator.com/mod.php?mod_id=318267) | In-cab GPS map/track display on supported configurations. Not a universal external display API. |
| S283 | [Dashboard Live](https://www.farming-simulator.com/mod.php?mod_id=328619), [Vanilla vehicle support](https://www.farming-simulator.com/mod.php?mod_id=328622&title=fs2025) | Cab-display ecosystem with vehicle preparation; compatibility and license review pending. |
| S284 | [Universal Work Cameras](https://farming-simulator.com/mod.php?mod_id=372801&title=fs2025) | Five configurable channels for compatible implements and vehicles; author describes preview, moving attachments, server synchronization. Not proof of five simultaneous streams. |
| S285 | [Directors Camera](https://rhodtehmod.itch.io/directors-camera-fs25) | Free/name-your-price camera tool, keyframes, follow/orbit, lens smoothing, multiplayer client-local views according to author. No independent runtime test or code license review. |
| S286 | [Dynamic Vehicle Camera](https://www.farming-simulator.com/mod.php?mod_id=374673), [Auto Camera Steering Pro](https://www.farming-simulator.com/mod.php?mod_id=378089) | Smoothing, vehicle/implement following, input remapping; competing camera hooks and restoration required. |
| S287 | [Parasuraman, Sheridan and Wickens, 2000](https://doi.org/10.1109/3468.844354) | Human interaction with automation: separate information acquisition, analysis, selection, implementation. Context-dependent human performance. |
| S288 | [Horvitz, Principles of mixed-initiative user interfaces, 1999](https://doi.org/10.1145/302979.303030) | Coupling direct manipulation and intelligent automation; trade-offs, user control. |
| S289 | [Variable autonomy in mobile manipulators mini-review, 2025](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2025.1540476/full) | Distinguishes shared control and changing autonomy levels; relevant beyond driving, but not game validation. |
| S290 | [NASA Task Load Index](https://www.nasa.gov/human-systems-integration-division/nasa-task-load-index-tlx/) | Established subjective workload instrument; apply according to manual, separate enjoyment/agency metrics. |
| S291 | [W3C WCAG 2.2](https://www.w3.org/TR/wcag22/) | Accessibility reference for browser UI: keyboard, focus, contrast, non-color encodings. Native game UI adapted to feasible engine support, no claimed conformance. |
| S292 | [Lamport, Time, Clocks and the Ordering of Events, 1978](https://doi.org/10.1145/359545.359563) | Causal/logical ordering distinct from physical time; use server order and explicit epochs, do not order by wall-clock timestamps alone. |
| S293 | [Burrows, Chubby, OSDI 2006](https://www.usenix.org/legacy/event/osdi06/tech/full_papers/burrows/burrows_html/index.html) | Locking and sequencer design; conceptual precedent for resource-side fencing, not need for a distributed lock service. |
| S294 | [Fiedler, Snapshot Interpolation](https://www.gafferongames.com/post/snapshot_interpolation/) | Practitioner technical reference on interpolating received state rather than assuming deterministic physics; presentation only, not a trusted command protocol. |
| S295 | [He, Cohen and Salesin, The Virtual Cinematographer, 1996](https://www.microsoft.com/en-us/research/publication/the-virtual-cinematographer-a-paradigm-for-automatic-real-time-camera-control-and-directing/) | Hierarchical event-specific camera idioms and editing; FAE must not reposition filmed actors to improve framing. |
| S296 | [Christie et al., Camera Control in Computer Graphics, 2008](https://doi.org/10.1111/j.1467-8659.2008.01181.x) | Review of camera placement, optimization, occlusion and expressive camera control. |
| S297 | [Lino et al., A Real-time Cinematography System for Interactive 3D Environments, 2010](https://doi.org/10.2312/SCA/SCA10/139-148) | Event-driven visibility-aware viewpoints, camera paths and editing. |
| S298 | [Markowitz et al., Intelligent Camera Control Using Behavior Trees, 2011](https://doi.org/10.1007/978-3-642-25090-3_14) | Alternative hierarchical camera director for tracking, lens and framing. |
| S299 | [OBS WebSocket protocol](https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.json) | Current protocol includes scene selection, replay buffer status/save, recording chapter (format-specific), output stats. Complements S28; pin version and negotiate capabilities. |
| S300 | [OBS Game Capture](https://obsproject.com/kb/game-capture-source), [Browser Source](https://obsproject.com/kb/browser-source) | Windows-specific Game Capture; other OS capture mechanisms; browser-based telemetry overlays. Not additional game viewpoint creation. |
| S301 | [OBS Hardware Encoding](https://obsproject.com/kb/hardware-encoding), [Encoding Performance Troubleshooting](https://obsproject.com/kb/encoding-performance-troubleshooting/) | Hardware encoding can offload CPU but rendering and browser sources still consume resources. Profile encoder/render/network drops separately. |

## Phase IX — pinned source and dependency audit

| ID | Source | What it establishes / limitation |
|---|---|---|
| S302 | [UAL pinned source tree](https://github.com/loki79uk/FS25_UniversalAutoload/tree/feb4b7330821228d9bd439009256965606bcb563) | 26 Lua files; no license-named file located; unresolved; geometry research / opt-in shortcut compatibility only. Tree snapshot, not runtime evidence. |
| S303 | [VDT pinned source tree](https://github.com/VertexDezign/VDTelemetry/tree/462833a30f294dac071368482388554961dbcf84) | 189 Lua files; MIT root and vdTelemetry; per-file review; preferred telemetry candidate. Tree snapshot, not runtime evidence. |
| S304 | [OD pinned source tree](https://github.com/DTM-Mods/FS25_AutoDrive/tree/2d491d9d3e4ca41923931ccc0de1b0a2ab219af6) | 173 Lua files; MIT claimed by README; verify file-level; alternative AD baseline. Tree snapshot, not runtime evidence. |
| S305 | [CP-M pinned source tree](https://github.com/antler22/Courseplay_FS25/tree/4a13d2ebd4d4b9d72f169873368e6a46c3b3b883) | 273 Lua files; LICENSE present; verify derivative terms; manual combine baseline. Tree snapshot, not runtime evidence. |
| S306 | [CP-S pinned source tree](https://github.com/scrapjo/Courseplay_FS25/tree/2f796a5f37e4e42ac9c6972576eb7f60d45d55aa) | 253 Lua files; LICENSE present; verify derivative terms; tree-only fork baseline candidate. Tree snapshot, not runtime evidence. |
| S307 | [WM pinned source tree](https://github.com/CSchoch/FS25_WorkflowManager/tree/cc580fcb2e68497adb0731e827576851b012656a) | 54 Lua files; no license-named file located; unresolved; workflow comparison and interoperability. Tree snapshot, not runtime evidence. |
| S308 | [NET pinned source tree](https://github.com/Alcyoneus01/fs25-autodrive-netgen/tree/d5d5d33def37b7fc141c7c69156538ab6889bee5) | 0 Lua files; MIT stated in README; notices present; offline mapping comparison. Tree snapshot, not runtime evidence. |
| S309 | [GPS pinned source tree](https://github.com/Hans-Reiner/FS25_CourseplayGps/tree/bbc935896a34706cc72ce91bf6caf518acf00d44) | 3 Lua files; no license-named file located; unresolved; manual field navigation baseline. Tree snapshot, not runtime evidence. |
| S310 | [UME pinned source tree](https://github.com/exekx/FS25_CourseplayPlayerUnload/tree/576443c1f600818c79478fdcaeba9bfbb2c466cc) | 5 Lua files; GPLv3 claimed; LICENSE present; cooperative harvest baseline. Tree snapshot, not runtime evidence. |
| S311 | [Andrew Walker Dubins-Curves](https://github.com/AndrewWalker/Dubins-Curves) | Common origin identified by notices in both pinned Lua implementations. Preserve provenance and verify license per file. |
| S312 | [SourcererCC, ICSE 2016](https://doi.org/10.1145/2884781.2884877) | Token-based near-miss clone detection; inspires full corpus method, not executed here. |
| S313 | [Tree-sitter](https://tree-sitter.github.io/tree-sitter/) | Parser-based concrete syntax trees; candidate for function/block extraction, Lua dialect coverage test needed. |
| S314 | [geo Rust library](https://docs.rs/geo/latest/geo/) | Planar topology, Boolean operations, validation, buffers; review selected features and transitive licenses. |
| S315 | [rstar](https://github.com/georust/rstar) | R*-tree; dual MIT/Apache-2.0 declared; benchmark static versus moving object indexes. |
| S316 | [pathfinding](https://docs.rs/pathfinding/latest/pathfinding/) | Generic A*, Dijkstra and flow algorithms; candidate rather than dependency decision. |
| S317 | [rich VRP solver](https://github.com/reinterpretcat/vrp) | Apache-2.0 declared; rich VRP candidate, maintainer explicitly calls project experimental with limited support. |
| S318 | [HiGHS](https://highs.dev/) | MIT declared; LP/MIP/QP solver with native C++ implementation; offline exact/optimization comparison. |
| S319 | [OR-Tools CP-SAT](https://developers.google.com/optimization/cp/cp_solver/) | Integer formulation and explicit result statuses; validate scaling and overflow; reference first. |
| S320 | [tract](https://github.com/sonos/tract) | CPU ONNX inference candidate; MIT/Apache-2.0 original code, distinct third-party protobuf notices. |
| S321 | [ort](https://docs.rs/ort/latest/ort/) | Rust ONNX Runtime binding, native runtime packaging and provider constraints need review. |
| S322 | [rusqlite](https://docs.rs/rusqlite/latest/rusqlite/) | SQLite wrapper candidate for local journal; bundled/system builds have different implications. |
| S323 | [cargo-deny checks](https://embarkstudios.github.io/cargo-deny/checks/index.html) | Licenses, duplicate crates, vulnerabilities and source checks; not a full legal audit. |
| S324 | [cargo-vet](https://mozilla.github.io/cargo-vet/) | Version-specific third-party review and audit reuse. |
| S325 | [REUSE specification](https://reuse.software/spec/) | Candidate file-level license metadata policy; verify applicable version before adoption. |
| S326 | [SLSA specification](https://slsa.dev/spec/) | Candidate build provenance policy; do not claim a level until verified. |

## Phase X — standards, interoperability and transfer

Screened 2026-11-29. Rechecked S21–S27, S31–S32, S54–S56, S62–S66, S236. Public catalogue/abstract/scope and official announcements, not licensed full-text clause extraction, conformity testing or legal advice. Country and cross-domain coverage remains partial. Existing source IDs retained; national adoptions, related papers and versions are not independent evidence.

| ID | Source | Evidence / limitations |
|---|---|---|
| S327 | [ISO/TC 23/SC 19 catalogue](https://www.iso.org/committee/47156/x/catalogue/) | Edition control for agricultural electronics; 25119-2:2018 withdrawn, 2019 current and revisions under development; 11783 parts tracked individually. |
| S328 | [ISO 10975:2023](https://www.iso.org/standard/82670.html) | Operator-controlled auto-guidance; excludes machines not requiring onboard primary operator; complex control integrity addressed separately. |
| S329 | [ISO 12188-1:2010](https://www.iso.org/standard/51271.html) | Dynamic GNSS positioning test scope, confirmed 2026; use as reference, not claim of conformance. |
| S330 | [ISO 12188-2:2012](https://www.iso.org/standard/54926.html) | Straight/level satellite-guided steering evaluation, lateral deviation of representative point; confirmed 2023. |
| S331 | [ISO 4254-1:2013](https://www.iso.org/standard/55910.html) | General agricultural-machine design and verification; amendment and exclusions, machine-specific parts take precedence within scope; confirmed 2026. |
| S332 | [ISO 13849-1:2023](https://www.iso.org/standard/73481.html) | General high-demand/continuous-mode machinery safety-related control parts; not automatic substitution for agricultural series. |
| S333 | [DIN EN ISO 18497-1:2025-04](https://www.dinmedia.de/de/norm/din-en-iso-18497-1/368369724) | German adoption of EN ISO 18497-1:2024; same technical lineage as S22; obtain licensed text and check national foreword. |
| S334 | [ASABE Published Standards, May 2026](https://asabe.org/publications-standards/standards-development/national-standards/published-standards) | Catalogue: ASABE/ISO 12188-2:2012 OCT2015 (R2023), machine, coupling, materials, storage and husbandry standards; no 18497/25119 match in displayed catalogue, not proof of no adoption. |
| S335 | [China GB/T 46270-2025](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=0C95693C0251AD5FF5FB98B4EAD126F0) | BDS automatic driving for agricultural machines; issued 2025-08-29, effective 2026-03-01; catalogue only. |
| S336 | [China GB/T 39521-2020](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=E1DE4F6A8E622FEB56975769EB2ACBC5) | Operator-controlled auto-guidance safety; catalogue says adopted international standard, exact edition/deviations not verified. |
| S337 | [China GB/T 43478-2023](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=651F3D0EAFB4F88F70037DB88E29C327) | Automatic assistant steering general specification; current catalogue status. |
| S338 | [China GB/T 37164-2018](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=ED630205EC3F561E685A9DA8101F7A09) | Performance evaluation for self-propelled agricultural guidance; comparison test method pending. |
| S339 | [California 8 CCR 3441](https://www.dir.ca.gov/title8/3441.html) | Official rule, generally requires operator at controls while moving under own power, exceptions; state and workplace applicability/variances must be assessed. |
| S340 | [Brazil NR-31 official index](https://www.gov.br/trabalho-e-emprego/pt-br/acesso-a-informacao/participacao-social/conselhos-e-orgaos-colegiados/comissao-tripartite-partitaria-permanente/normas-regulamentadoras/normas-regulamentadoras-vigentes/norma-regulamentadora-no-31-nr-31) | Rural occupational safety across farming, livestock, silviculture, forestry and aquaculture; official index, not full analysis. |
| S341 | [BIS Know Your Standard](https://www.bis.gov.in/Know-Your-Standard/?lang=en) | National standards discovery, amendments and testing schemes. Catalogue inspection confirmed IS 19262:2025, electric agricultural tractor test code, and listed 2026 PTO/drawbar/braking test standards; retrieve by number before full review. |
| S342 | [UK HSE farm machinery](https://www.hse.gov.uk/agriculture/topics/machinery/) | Farm machinery design, maintenance, workplace transport, overturning, handling and lifting guidance; legal specifics pending. |
| S343 | [EU Regulation 167/2013](https://eur-lex.europa.eu/eli/reg/2013/167/oj/eng) | Agricultural/forestry vehicle type approval; does not override road safety; obtain current consolidated text and applicable acts. |
| S344 | [German AFGBV](https://www.gesetze-im-internet.de/afgbv/BJNR098610022.html) | Autonomous vehicle operation/approval in defined operating areas; consolidated text lists 12 May 2026 amendment; vehicle-class applicability pending. |
| S345 | [ISO 34503:2023](https://www.iso.org/standard/78952.html) | Road ADS operational design domain taxonomy; conceptual analogy only for agricultural operation profiles. |
| S346 | [ISO 21448:2022](https://www.iso.org/standard/77490.html) | Road SOTIF: functional insufficiencies and foreseeable misuse; distinct from faults/cybersecurity; new working draft not binding. |
| S347 | [EASA UAS rules, June 2026](https://www.easa.europa.eu/en/document-library/easy-access-rules/online-publications/easy-access-rules-unmanned-aircraft-systems?erules-id=ERULES-1963177438-15550) | Open category excludes dropping material; distinguish operation type and required authorization. |
| S348 | [FAA agricultural UAS Part 137](https://www.faa.gov/uas/advanced_operations/dispensing_chemicals) | Agricultural dispensing certification and exemptions; not generic permission for drone spraying. |
| S349 | [IMO MASS Code adoption, 22 May 2026](https://www.imo.org/en/mediacentre/pressbriefings/pages/imo-adopts-mass-code.aspx) | Non-mandatory code effective 1 July 2026; cargo ship scope, not automatic approval for small inland vessels. |
| S350 | [ISO 11783-1:2017](https://www.iso.org/standard/57556.html) | Overall tractor/implement data communication architecture; individual part edition mapping required. |
| S351 | [ISO 11783-10:2015](https://www.iso.org/standard/61581.html) | Task-controller and management system interchange; edition confirmed 2026. |
| S352 | [ISO 11783-14:2013](https://www.iso.org/standard/43984.html) | Recorded operator function sequences/headland management; separate from autonomous permission. |
| S353 | [ISO 11783-12:2019](https://www.iso.org/standard/71184.html) | Diagnostics services; replacement draft under development. |
| S354 | [AEF ISOBUS database](https://www.aef-isobus-database.org/isobusdb/login.jsf) | Certified combination functionality checks; no claim of data access or device certification. |
| S355 | [Open-Agriculture AgIsoStack++](https://github.com/Open-Agriculture/AgIsoStack-plus-plus) | MIT-declared C++ ISO11783/J1939 candidate incl VT, TC, diagnostics; research-only virtual interface; no safety certification inferred. |
| S356 | [Open-Agriculture repositories](https://github.com/Open-Agriculture) | Experimental AgIsoStack-rs listed; not production-ready by assumption. |
| S357 | [VDA 5050 v3.0](https://www.vda.de/en/press/press-releases/2026/260421_PM_VDA_5050_EN) | April 2026 release announcement; free navigation zones, path sharing and power-saving; intralogistics recommendation. |
| S358 | [StanForD2010 schemas](https://www.skogforsk.se/english/projects/stanford/stanford-2010/) | Forestry production data and versioned schemas, REST v1 and 2026 regeneration draft; not machine control authorization. |
| S359 | [ISO 19111:2019](https://www.iso.org/standard/74039.html) | Coordinate referencing and transformations including local and moving frames; two amendments and revision status. |
| S360 | [ISO 19156:2023](https://www.iso.org/standard/82463.html) | Observation, feature and sample data schema; useful for soil/sensor provenance. |
| S361 | [OGC SensorThings API](https://www.ogc.org/standards/sensorthings/) | Version 2.0 and separate tasking standards listed; evaluate read-only observation adapter first. |
| S362 | [ROS REPs](https://reps.openrobotics.org/) | REP 103 units/coordinates, REP 105 mobile frames; map/odom/body separation candidate. |
| S363 | [NIST SP 800-82 Rev. 3](https://csrc.nist.gov/pubs/sp/800/82/r3/final) | OT security guidance; Rev. 4 initial public draft in September 2026, not final. |
| S364 | [IEC 62443-4-1:2018](https://webstore.iec.ch/en/publication/33615) | Secure development lifecycle for IACS product developers/maintainers; distinct integrator/operator scope. |
| S365 | [EU Cyber Resilience Act 2024/2847](https://eur-lex.europa.eu/legal-content/EN-DE/TXT/?from=EN&uri=CELEX%3A32024R2847) | Open source and commercial/steward distinction; donations alone not determination; scope and transition review pending. |
| S366 | [EU Data Act 2023/2854](https://eur-lex.europa.eu/legal-content/EN/TXT/?qid=1706518530883&uri=CELEX%3A32023R2854) | Connected product data access and metadata; not a right to arbitrary actuator control; review applicability and exceptions. |
| S367 | [UNECE WP.29 references](https://unece.org/transport/road-transport/reference-documents) | ADS validation, UN R155/R156 security and updates; road-vehicle categories and applicability pending. |
| S368 | [ISO 730:2009](https://www.iso.org/standard/41233.html) | Rear three-point linkage categories/dimensions; 2014 amendment; machine capability descriptor reference. |
| S369 | [ISO ICS 65.060.10 catalogue](https://www.iso.org/ics/65.060.10/x/) | PTO ISO 500 parts/editions and tractor interface standards; acquire specific applicable text. |
| S370 | [OECD Tractor Codes](https://www.oecd.org/en/topics/sub-issues/tractors.html) | Harmonized performance, noise and protective-structure testing; test reports candidate calibration evidence, not autonomous certification. |
| S371 | [GS1 EPCIS 2.0 overview](https://support.gs1.org/support/solutions/articles/43000755325-what-is-electronic-product-code-information-services-epcis-) | Traceability event vocabulary incl object, time, location and context; export journal, not second stock ledger. |
| S372 | [Aby et al., Safety Risk Assessment of an Autonomous Agricultural Machine, 2024](https://doi.org/10.13031/jash.15756) | Older ISO 18497 edition case study; ergonomics and limited historical evidence; no generalization to 2024 series. |
| S373 | [Aby and Issa, Safety of Automated Agricultural Machineries, 2023](https://doi.org/10.3390/safety9010013) | Systematic review of perception, risk mitigation and human factors; predates 2024 series. |
| S374 | [Konya and Kikuchi, Risk Analysis, Safety Assurance Requirements, and Safety Evaluation Test, 2024](https://doi.org/10.6090/jarq.58.141) | Japanese robotic agricultural machinery safety research; abstract and bibliographic scope, full methods pending. |
| S375 | [Christiansen et al., Platform for evaluating sensors and human detection in autonomous mowing operations, 2017](https://doi.org/10.1007/s11119-017-9497-6) | Field sensing and occluded/lying human detection; related to FieldSAFE S56; avoid treating as independent validation. |
| S376 | [Robot Learning From Randomized Simulations: A Review, 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC9038844/) | Sim-to-real domain randomization review; calibration and held-out real evidence still required. |
| S377 | [Validation Scores to Evaluate Detection Capability of Sensor Systems, 2024](https://doi.org/10.3390/electronics13122396) | Outdoor sensor assessment and REDA; authors note need to define required scores; not a universal safety threshold. |
| S378 | [Integrated digital twins for agricultural machinery and robotics, 2026](https://doi.org/10.1016/j.jafr.2026.103051) | Review excerpt: system identification, simulation training, real validation and iterative calibration; full review appraisal pending. |


## Phase Xb — Coverage challenge and targeted gap discovery

Targeted searches on 2026-11-29. Official documentation, repository descriptions, reviews and abstracts; no full systematic screening or runtime evidence.

| ID | Source | What it establishes / limitation |
|---|---|---|
| S379 | [GIANTS Wearable LUADOC v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=823&version=script) | Native damage, repair price and operating wear; repairVehicle charges the owning farm on server and resets damage. Runtime and interaction with mods pending. |
| S380 | [GIANTS MissionManager LUADOC v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=59&class=561&version=engine) | Native mission identity, status, permitted field work, generation and start/finish lifecycle. Do not duplicate mission payout or permission. |
| S381 | [GIANTS PlaceableIncomePerHour LUADOC v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=741&version=engine) | Hourly-income specialization; do not infer physically generated electricity from monetary income. |
| S382 | [GIANTS ConstructionScreen LUADOC v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=17&version=script) | Construction interface and brush action surfaces; not a verified automated building or survey API. |
| S383 | [TerraFarm](https://github.com/scfmod/FS25_TerraFarm) | Equipment-driven terrain deformation, material selection, map resources and landscaping permissions as described by author; source/license and in-game material conservation audit pending. |
| S384 | [TerraFarm releases](https://github.com/scfmod/FS25_TerraFarm/releases) | 1.6.5.0 release notes, digging/discharge and terrain collision changes; distinct versions require tests; no actual installed test. |
| S385 | [TerraFarm Machines addon](https://github.com/scfmod/FS25_TerraFarmMachines) | Third-party machine configuration examples, excavators and dozers; potential capability discovery fixtures. |
| S386 | [Mining Layers documentation](https://github.com/FrittePlayz/FS25_MiningLayers) | Depth-dependent geological layers and spoil tracking described; README says source no longer published and download-key distribution. Compatibility-only candidate; no code reuse assumption or paywall dependency. |
| S387 | [Terenzi and Hutter, Toward Autonomous Excavation Planning (2024)](https://doi.org/10.1109/TFR.2024.3485037) | Site map, target excavation geometry, global pose selection, local soil-moving and digging trajectories; actual method and field results must be appraised, not FS performance. |
| S388 | [Liu and Kim, Autonomous Earthwork Machinery for Urban Construction (2025)](https://doi.org/10.3390/buildings15142570) | Review describes 157 included papers across control, fleet coordination and safety; bibliography expansion seed. |
| S389 | [Peng et al., Multi-visit vehicle routing for earthwork hauling (2026)](https://doi.org/10.1016/j.tre.2026.105007) | Arc-flow model, makespan bounds and bottleneck heuristic for repeated cut/fill transport; benchmark candidate. |
| S390 | [Fernandes et al., Optimization Model for Earthwork Allocations Considering the Construction of Multiple Haul Roads (2024)](https://doi.org/10.1061/JCEMD4.COENG-13922) | GIS and joint haul-road/material allocation; reference for infrastructure plus logistics decisions. |
| S391 | [Cho et al., Collaborative learning architecture for autonomous excavator planning and execution (2026)](https://doi.org/10.1016/j.autcon.2025.106742) | Hierarchical planning, demonstrations and simulated digging; compare with deterministic baseline before adoption. |
| S392 | [Advanced Maintenance ModHub](https://www.farming-simulator.com/mod.php?mod_id=307003&title=fs2025) | Maintenance-dependent random breakdowns and operating hours; author-described behavior only. |
| S393 | [Extended Vehicle Maintenance ModHub](https://www.farming-simulator.com/mod.php?mod_id=363077) | Service downtime and repair alternatives, collision damage and malfunctions; overlap with other wear writers. |
| S394 | [Realistic Vehicle Service ModHub](https://www.farming-simulator.com/mod.php?mod_id=359741&title=fs2025) | Warmup, breakdown and recovery markers, transition-based recovery; classify shortcuts separately from physical towing. |
| S395 | [Zhang et al., Fault Diagnosis and Intelligent Operations and Maintenance for Agricultural Machinery (2026)](https://doi.org/10.3390/s26175679) | Qualitative review of 195 publications; notes weak fleet-scale, prognosis and repair verification evidence. Bibliography and supplement for deeper research. |
| S396 | [Digital twin-based approaches for agricultural machinery damage prediction and maintenance (2025)](https://doi.org/10.1093/jcde/qwaf097) | Review of digital-twin maintenance models; actual dataset/field validation and license review pending. |
| S397 | [Rice Field Control ModHub](https://www.farming-simulator.com/mod.php?mod_id=378070&title=fs2025) | Author describes remote target levels using native flooding system rather than instant addition. Test actual pump and water source behavior. |
| S398 | [Manual Field Flooding ModHub](https://www.farming-simulator.com/mod.php?mod_id=307421&title=fs2025) | Requires nearby water tanker for rice filling; explicit material-supply integration case. |
| S399 | [Greenhouse Automatic Watering ModHub](https://www.farming-simulator.com/mod.php?mod_id=303379) | Automatic billed water; distinguish paid virtual supply from physical pipe or tank transfer. |
| S400 | [US EPA EPANET](https://www.epa.gov/water-research/epanet) | Pressurized water networks, pump curves, tank levels, demand and energy; model candidate for water, not uncalibrated slurry rheology. |
| S401 | [Optimal irrigation scheduling for sustainable agriculture (2025)](https://doi.org/10.1016/j.agwat.2025.109986) | Pump and network capacity plus electricity-cost scheduling studied in South Tyrol; local reported savings not transferable without test. |
| S402 | [Dynamic Market ModHub](https://www.farming-simulator.com/mod.php?mod_id=366174&title=fs2025) | Seasonal plus additional market changes, price impact from sales, stock and server authority; use installed price rules. |
| S403 | [Bank and Credit ModHub](https://www.farming-simulator.com/mod.php?mod_id=361360&title=fs2025) | Game credit types, asset and income-dependent borrowing constraints; no real credit advice or duplicate finance writer. |
| S404 | [Snow Contracts ModHub](https://www.farming-simulator.com/mod.php?mod_id=354811&title=fs2025) | Compensates clearing eligible non-owned areas, background daily settlement rather than standard mission; owner-specific policy required. |
| S405 | [Official ModHub contracts search](https://www.farming-simulator.com/mods.php?filter=search&page=0&searchMod=better+contracts&title=fs2025) | Discovery surface includes Better Contracts, Supply & Transport Contracts, Kommunal Services and other candidates; individual source and behavior review outstanding. |
| S406 | [Layout optimization of multi-level cold chain storage facilities (2025)](https://pubmed.ncbi.nlm.nih.gov/39932928/) | Facility count, location, type and capacity under transportation and scale constraints; deeper methods review pending. |
| S407 | [GIANTS Pumps N Hoses release (2026-09-08)](https://www.farming-simulator.com/newsArticle.php?country=be&lang=fr&news_id=707) | Official free content with more than 40 items and manure separation, pumping and biogas systems; verify runtime and physical flow. |

## Phase XI — construction, earthwork, surveying and mining

| ID | Source | What it establishes / limitation |
|---|---|---|
| S408 | [TerraFarm pinned tree](https://github.com/scfmod/FS25_TerraFarm/tree/b50e677cdef062d605ab188f8982ae1faa2789e7) | 195 blobs, 93 Lua files; selected source audit only; no runtime. |
| S409 | [TerraFarm pinned license](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/LICENSE.md) | CC BY-NC-ND 4.0; README invites forks but redistribution/adaptation rights require clarification; no code import. |
| S410 | [TerraFarm configuration index](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/docs/INDEX.md) | Eight documented machine types, mod configuration discovery, interactive controls; distinguish configuration from validated execution. |
| S411 | [TerraFarm map resources](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/docs/MAP_RESOURCES.md) | Map info-layer and configurable material yield; no demonstrated finite 3-D deposit or physical mass conservation. |
| S412 | [TerraFarm excavator shovel configuration](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/docs/MACHINE_EXCAVATOR_SHOVEL.md) | Stationary digging attachment and fillUnit/shovel requirements; documented settings. |
| S413 | [TerraFarm compactor configuration](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/docs/MACHINE_COMPACTOR.md) | Brush flatten/smooth/lower/paint modes; no physical density measurement established. |
| S414 | [TerraFarm MachineWorkArea](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/scripts/MachineWorkArea.lua) | Input lower/grade and output raise/grade paths; separate area targets and mode-dependent behavior. |
| S415 | [TerraFarm LandscapingInputFlatten](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/scripts/landscaping/LandscapingInputFlatten.lua) | Brush-based deformation, modified-area tracking, callback and blocked-area limits; not a geotechnical solver. |
| S416 | [TerraFarm LandscapingOutputFlatten](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/scripts/landscaping/LandscapingOutputFlatten.lua) | Preview then apply condition; radius-based threshold; observe actual postcondition. |
| S417 | [TerraFarm ResourceManager](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/scripts/ResourceManager.lua) | Loads resource layers and resolves fill types at world position; inspect persistence/depletion in runtime. |
| S418 | [TerraFarm Machine specialization](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/scripts/specializations/Machine.lua) | Registered mode/area/state functions, save/load and server checks; exact supported calls/authority require test. |
| S419 | [TerraFarm path-shaped landscaping areas](https://github.com/scfmod/FS25_TerraFarm/blob/b50e677cdef062d605ab188f8982ae1faa2789e7/scripts/landscaping/LandscapingAreaPath.lua) | Path segments and deformation target parameters; no autonomous vehicle trajectory implied. |
| S420 | [Additional Filltypes ModHub](https://farming-simulator.com/mod.php?mod_id=311740&title=fs2025) | Advertised additional aggregate and mineral materials; installed fill type IDs and recipes authoritative. |
| S421 | [Gravel Factory ModHub](https://farming-simulator.com/mod.php?mod_id=313499&title=fs2025) | Stone-to-aggregate processing; physical inlet/outlet acceptance and throughput untested. |
| S422 | [Limeworks AFT ModHub](https://www.farming-simulator.com/mod.php?mod_id=374477) | Released 2026-11-25, distinct conversion ratios, crusher hopper and outlet; distribution shortcut must be opt-in. |
| S423 | [Cement Factory ModHub](https://www.farming-simulator.com/mod.php?mod_id=363658&title=fs2025) | Stone-to-cement product game recipes; not real cement chemistry. |
| S424 | [GIANTS official FS25 press center](https://press.giants-software.com/category/fs25?lang=en) | Official description of farm buildings, repeatable projects and community monuments; inspect runtime tasks and actual stage semantics. |
| S425 | [Fernandes et al., earthworks systematic mapping (2022)](https://doi.org/10.1139/cjce-2022-0185) | 71 studies selected from 5785 records, 1958–2021; allocation, fleet, routing and scheduling; bibliography screening seed, not reproduced. |
| S426 | [Johns et al., HEAP robotic excavation and dry stone construction (2023)](https://rsl.ethz.ch/robots-media/heap.html) | HEAP project and Science Robotics paper eabp9758; field machine with sensors and hydraulics; no transfer guarantee. |
| S427 | [Zhang et al., autonomous excavator system (2021)](https://doi.org/10.1126/scirobotics.abc3164) | Hierarchical perception/planning/control for field loading, trench and waste; author-reported intervention rate and throughput. |
| S428 | [RL-based bucket filling (2024)](https://doi.org/10.1109/TFR.2024.3432508) | Analytical FEE training model and field trials on excavator; compare with deterministic baseline; no policy imported. |
| S429 | [Servin et al., multiscale terrain dynamics (2021)](https://doi.org/10.1186/s40323-021-00196-3) | Multiscale DEM and rigid-body terrain interaction; offline fidelity reference; implementation rights separate from paper. |
| S430 | [Constructability-aware grading optimization (2026)](https://www.mdpi.com/2076-3417/16/19/9425) | Joint grade choice and earthwork allocation with constructability; methods and benchmark artifacts need independent review. |
| S431 | [Truck–shovel simulation-based optimization (2019)](https://doi.org/10.1016/j.simpat.2019.04.006) | Stochastic coupled fleet and dispatch across pits; reuse generic physical scheduling model. |
| S432 | [Energy-efficient stochastic mine dispatch (2025)](https://doi.org/10.1016/j.simpat.2024.103026) | Simulation framework for haulage energy, emissions and operating performance; no site transfer guarantee. |
| S433 | [Adaptive dispatch under uncertainty (2026)](https://doi.org/10.1016/j.cie.2026.112378) | Simulation calibrated against operational data; two-level RL truck/shovel/crusher coordination; compare exact and heuristic baselines before ML. |
| S434 | [Autonomous mine routing with material blending (2025)](https://doi.org/10.1007/s42524-025-4205-0) | Connect material grades and truck routes; exact methods for study formulation. |
| S435 | [UAV earthwork volumetrics (2014)](https://doi.org/10.1061/(ASCE)SU.1943-5428.0000138) | Stockpile DTM comparison before and after excavation; survey accuracy is context-dependent. |
| S436 | [UAV vegetation-removal and earthwork DTM (2026)](https://www.mdpi.com/2504-446x/10/1/30) | Compare LiDAR, photogrammetry and ground filtering; beware surface/ground confusion and unobserved areas. |
| S437 | [USGS 3DEP standards and specifications](https://www.usgs.gov/ngp-standards-and-specifications/3d-elevation-program-standards-and-specifications) | Elevation products and lidar quality metadata; version control and regional variability; no FS accuracy assumption. |
| S438 | [USGS DEM coordinate and datum guidance](https://www.usgs.gov/faqs/what-projection-horizontal-datum-vertical-datum-and-resolution-a-usgs-digital-elevation-model) | DEM resolution, horizontal/vertical reference and projection distinctions; explicit frame metadata. |
| S439 | [FHWA Earthwork Design](https://highways.dot.gov/federal-lands/pddm/dpg/earthwork-design) | Bank/loose/compacted volume differences and variable swell/shrink; coefficients must be measured, not imported as universal constants. |
| S440 | [buildingSMART IFC 4.3](https://www.buildingsmart.org/standards/bsi-standards/industry-foundation-classes/) | IFC 4.3.2.0 and ISO 16739-1:2024 built-asset exchange; later optional importer, not a core dependency. |
| S441 | [IFC earthworks cuttings semantics](https://standards.buildingsmart.org/IFC/RELEASE/IFC4_3/HTML/concepts/Object_Composition/Element_Voiding/Earthworks_Cuttings/content.html) | Cut geometry, voided elements, fill relationships; potential project exchange semantics. |
| S442 | [ISO 19014-1:2026](https://www.iso.org/standard/87988.html) | October 2026 replacement edition of earthmoving functional safety methodology; public abstract, full text and applicability review required. |
| S443 | [ISO 15817:2012](https://www.iso.org/standard/46237.html) | Remote operator control, excludes autonomous control; scope separation and confirmation 2023. |
| S444 | [ISO 20474-1:2017](https://www.iso.org/standard/60734.html) | General earthmoving safety and machine family parts; ISO 17757 separate autonomous requirements. |
| S445 | [ISO/CD 6135](https://www.iso.org/standard/84505.html) | Committee draft on intended functionality safety; not a published standard, monitor only; explicit scope exclusions. |
| S446 | [Chrono terrain model documentation](https://api.projectchrono.org/development/vehicle_terrain.html) | SCM, DEM, FEA and CRM terrain alternatives; computational fidelity tradeoff, no game runtime integration. |


## Phase XII — infrastructure, map authoring and game census

| ID | Source | Evidence and limits |
|---|---|---|
| S447 | [Static and dynamic facility layout review (2024)](https://doi.org/10.1016/j.arcontrol.2024.100970) | Survey of static/dynamic layout formulations and algorithms; scope manufacturing, not FS25. |
| S448 | [Facility layout planning literature review (2021)](https://doi.org/10.1080/00207543.2021.1897176) | 232 articles; taxonomy includes irregular geometry, layout assessment, material handling and multiple buildings. |
| S449 | [Discrete and continuous facility layout survey (2021)](https://doi.org/10.1108/JFM-02-2021-0019) | 166 papers; discrete/continuous and robust dynamic layout approaches. |
| S450 | [Integrated facility layout and aisle structure (2021)](https://doi.org/10.1016/j.ejor.2020.08.012) | MILP and branch-and-cut for jointly locating aisles and facilities; research baseline. |
| S451 | [Integrated device assignment and facility layout (2021)](https://doi.org/10.1016/j.jmsy.2020.11.015) | Joint optimization of handling devices and spatial layout, compared with sequential approach. |
| S452 | [Grain harvesting, storage and distribution DSS (2021)](https://doi.org/10.1016/j.knosys.2021.107037) | Discrete-time harvest logistics with moisture, quality, weather and storage alternatives; full replication pending. |
| S453 | [FAO Farm structures in tropical climates (1988)](https://www.fao.org/4/s1250e/s1250e00.htm) | Broad historical engineering reference: farmstead, structures, thermal environment, water, workshops, crop storage and external facilities; not current local design code. |
| S454 | [HSE Safe workplace transport in agriculture](https://www.hse.gov.uk/agriculture/topics/machinery/farm-vehicles-1.htm) | Vehicle/pedestrian segregation, suitable equipment, reduced reversing and safe site planning; jurisdiction-specific guidance. |
| S455 | [HSE Reversing](https://www.hse.gov.uk/workplacetransport/information/reversing.htm) | Drive-through loading/unloading and one-way layouts; qualitative screening, not universal dimensions. |
| S456 | [GIANTS PlaceablePlacement v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=753&version=script) | Overlap, ownership, snapping, orientation and test areas; runtime calls require probe. |
| S457 | [GIANTS Placeable v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=66&class=591&version=script) | Placement lifecycle, leveling, owned objects, physics and registration. Direct transform is not safe relocation. |
| S458 | [GIANTS PlaceableSilo v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=761&version=engine) | Fill levels and storage; not permission for direct stock writes. |
| S459 | [GIANTS PlaceableBunkerSilo v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=712&version=script) | Bunker snapping, overlap handling, ownership and sale lifecycle. |
| S460 | [GIANTS PlaceableSiloExtension v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=762&version=engine) | Storage extensions and placement validation; shared capacity semantics require runtime tests. |
| S461 | [GIANTS PlaceableHusbandryPallets v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=738&version=engine) | Spawn blockage, pending production and output handling; observe real effect. |
| S462 | [Construction Helper ModHub](https://www.farming-simulator.com/mod.php?mod_id=361863&title=fs2025) | Coordinates and local/global grid snapping; described behavior, no source license audit. |
| S463 | [Universal Map Editor ModHub](https://farming-simulator.com/mod.php?mod_id=374981&title=fs2025) | Selected live object relocation, protected infrastructure and server-admin restrictions; not arbitrary map editing. |
| S464 | [Maps4FS repository](https://github.com/ZenJakey/maps4fs) | Real elevation/OSM map templates and splines; inspect license and pinned snapshot before reuse. |
| S465 | [Maps4FS final release notice](https://maptoplay.com/mods/maps4fs-windows) | Publisher reports original project retired; avoid relying on unsupported binary. |
| S466 | [MapToPlay FS export workflow](https://maptoplay.com/docs/farming-simulator/workflow) | External map authoring and required GIANTS Editor handoff; optional only, offline alternative needed. |
| S467 | [MapToPlay FS export and GIANTS Editor](https://maptoplay.com/docs/farming-simulator/export-and-giants-editor) | Source-layer export, snapshot capture, attribution, editor save, fresh savegame test; autogeneration limitations. |
| S468 | [MapToPlay editor tools](https://www.maptoplay.com/docs/editor/tools) | Road and bridge authoring affordances; not runtime path or structural validity. |
| S469 | [GIANTS mapping tutorials](https://gdn.giants-software.com/videoTutorials2.php?LANGUAGE=de&c=7&p=0) | Official base, terrain, fields, farmland, shops, streets, splines, missions, audio and procedural placement lessons. |
| S470 | [GIANTS documentation and tool index](https://gdn.giants-software.com/documentation.php) | Editor, exporters, TestRunner, scripting and asset creation; version matching and license required. |
| S471 | [GIANTS HandTool v1.20 category](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=45&class=510&version=script) | Player tool family includes chainsaw, hands, flashlight, horse brush, pressure wash lance and spray can. |
| S472 | [GIANTS BeehiveSystem v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=66&class=590&version=script) | Hive registry, influence factor, honey outputs and pallet spawner. |
| S473 | [GIANTS BoatyardActivatable v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=9&class=161&version=script) | Purchase request when available, no authority for arbitrary boatyard changes. |
| S474 | [GIANTS FerryActivatable v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=34&class=402&version=script) | Activation preconditions and normal start; ferry capacity and boarding still need probes. |
| S475 | [GIANTS AbstractMission v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=59&class=560&version=script) | Mission status, completion, reward and permission semantics; no independent invented mission payouts. |
| S476 | [GIANTS RollercoasterActivatable v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=70&class=603&version=script) | Seat and player-entry request; preserve leisure agency and manual participation. |
| S477 | [GIANTS GuidedTourManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=44&class=509&version=script) | Goals, actions, progress and savegame data; optional human onboarding. |
| S478 | [GIANTS official FS25 feature and crop inventory](https://farming-simulator.com/about.php?platform=xbs) | Base-game marketing inventory of animals, crops, machines, weather, construction and GPS; PC-specific and DLC discovery separate. |
| S479 | [GIANTS FS25 DLC catalogue](https://www.farming-simulator.com/dlc.php?campaignIndex=6&country=gb&lang=en) | Official evolving catalogue; content and regional availability must be detected, not assumed. |
| S480 | [Deadwood The Next Chapter ModHub map](https://farming-simulator.com/mod.php?mod_id=355739&title=fs2025) | Example custom crops, mineral/oil/fuel/gold fill types, missions, quarry and constructibles; feature description only. |
| S481 | [IFC 4.3.2 documentation introduction](https://standards.buildingsmart.org/IFC/RELEASE/IFC4_3/HTML/content/introduction.htm) | Reference/alignment/design transfer views; optional future exchange, no automatic building approval. |

## Phase XIII — water and energy engineering

New entries are screened HTML documentation, mod descriptions, publication abstracts or catalogue scope. No full-text standards audit, no installed mod or runtime verification. Reuse earlier IDs S57/S174/S381/S397–S400/S407; links in the new section may complement rather than independently validate those sources.

| ID | Source | What it establishes / limitation |
|---|---|---|
| S482 | [GIANTS Pumps N Hoses equipment catalogue](https://www.farming-simulator.com/dlc-detail.php?dlc_id=fs25pumpsnhoses) | 51 items listed, physical hose combinations, pumps, tanks, compressors, separator and configurable digester/gas/power modules; complements S407; actual API unknown. |
| S483 | [Large-scale pipeline design for cattle and pig slurries (2005)](https://www.sciencedirect.com/science/article/pii/S1537511005000310) | Measured turbulent flow properties in large pipes and manure-specific pipeline design; historical experiments, not a universal pressure-loss equation. |
| S484 | [GIANTS PlaceableHusbandryWater v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=740&version=engine) | Age-specific liters/day aggregate; timeAdjustment; automatic purchased service vs remove stored water; native owner and server semantics. |
| S485 | [GIANTS ConnectionHoses v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=645&version=engine) | Socket connection and visual spline update; connected object is not proof of flow or material compatibility; pack-specific APIs pending. |
| S486 | [GIANTS ConnectionHoseManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=58&class=551&version=script) | Hose type/adapter/socket registry, mod XML and lifecycle; runtime topology and actual pumping require probes. |
| S487 | [GIANTS shallow-water simulation boundary API v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=23&function=656&version=engine) | Shallow-water solver boundary damping controls; no evidence of field hydrology, water quantity, readback or usable agronomic effects. |
| S488 | [Corteva Circular Pivot Irrigation ModHub](https://www.farming-simulator.com/mod.php?mod_id=321509) | Advertised deployable rotating fertilizer/herbicide applicator, not established irrigation water supply; explicit stop semantics. |
| S489 | [Irrigation Placeable ModHub](https://www.farming-simulator.com/mod.php?mod_id=305432) | Advertised decorative sprinkler with startup and stop delays; no established soil-water effect. |
| S490 | [Groundwater Pump ModHub](https://www.farming-simulator.com/mod.php?mod_id=306987) | Advertised water production and tanker loading or abstract distribution; no aquifer simulation established. |
| S491 | [Water Pump With Distribution ModHub](https://www.farming-simulator.com/mod.php?mod_id=306596) | Wind-themed water production with distributing output and zero elect-charge recipe input; no established physical pipes or electricity. |
| S492 | [Rainwater and Snow Harvesting Pit ModHub](https://www.farming-simulator.com/mod.php?mod_id=330727) | Rain capture, freeze/thaw and game-specific snow-to-water volume conversion; physical loading points described. |
| S493 | [Rain Fills Water Troughs ModHub](https://www.farming-simulator.com/mod.php?mod_id=367390) | Advertised rain-intensity-dependent filling and multiplayer support; potential competing water effect. |
| S494 | [Solarpanels ModHub](https://www.farming-simulator.com/mod.php?mod_id=304278) | Roof installation and hourly income claims; no measured electrical generation established. |
| S495 | [Charging Station With Solar Panels And Storage ModHub](https://www.farming-simulator.com/mod.php?mod_id=308337) | Advertised charging station and electric fuel trailer for field service; power, units and supply chain require probes. |
| S496 | [Charging Station ModHub](https://www.farming-simulator.com/mod.php?mod_id=346778) | Engine heater is decorative; vehicle charging advertised functional; not heat recovery. |
| S497 | [Rigitrac SKE 50 ELECTRIC ModHub](https://www.farming-simulator.com/mod.php?mod_id=334883) | Electric tractor candidate; validate actual charge and load-dependent consumption. |
| S498 | [Oil And Diesel Production Plant ModHub](https://www.farming-simulator.com/mod.php?mod_id=338487) | Game recipes, methane/diesel/water tanker, shared-throughput exception advertised; not chemical process model. |
| S499 | [Refined Wood Chips Sawdust Factory And Fuel Production Pack ModHub](https://www.farming-simulator.com/mod.php?mod_id=321300) | Wood and other fuel supply chain with optional accelerated modes; not physical chemistry evidence. |
| S500 | [Mini Biogas Plant ModHub](https://www.farming-simulator.com/mod.php?mod_id=308218) | Multiple feedstocks, gas/digestate/electric charge outputs, storage with ambiguous KW label; verify internal units and modes. |
| S501 | [BGAFD ModHub](https://www.farming-simulator.com/mod.php?mod_id=310481) | Autosale of methane/electricity and different rate presets; abstract sale distinct from physical delivery. |
| S502 | [FAO-56 chapter 8](https://www.fao.org/4/X0490E/x0490e0e.htm) | Root zone water balance and stress; complements S174. No universal irrigation prescription. |
| S503 | [Irrigation simulation-optimization review (2024)](https://doi.org/10.3390/w16172545) | Review of irrigation schedule simulation and optimization; screen candidate solvers, data and validation assumptions. |
| S504 | [Smart irrigation and scheduling review (2026)](https://doi.org/10.3390/w18172210) | District-scale allocation, digital twins and learning; review as literature seed, no algorithm selected. |
| S505 | [Integrated PV pumping and irrigation scheduling (2022)](https://doi.org/10.1109/MELECON53508.2022.9843017) | Mixed-integer nonlinear coupled electrical/hydraulic scheduling with actual pumping-station input data; not FS25 reproduction. |
| S506 | [PV-supplied pressurized irrigation scheduling (2023)](https://doi.org/10.1007/s10098-023-02486-3) | Irrigation rotation and PV sizing linked to head, flow and pump efficiency; design assumptions require review. |
| S507 | [Reliability-constrained PV water pumping design (2026)](https://doi.org/10.1038/s41598-026-65280-3) | Demand timing, enumeration check and uncertainty sensitivity; published accepted article, not universal sizing result. |
| S508 | [NC State DRAINMOD](https://bae.ncsu.edu/drainmod/) | Long-duration water-table and crop-response model for poorly drained soils; license and calibration pending. |
| S509 | [EPA SWMM](https://www.epa.gov/water-research/storm-water-management-model-swmm) | Runoff, open/closed conveyance, storage and quality model; separate from pressurized EPANET. |
| S510 | [EPA WNTR hydraulic simulation documentation](https://github.com/USEPA/WNTR/blob/main/documentation/hydraulics.rst) | EPANET and WNTR hydraulic solvers with pressure-dependent options; pin release and review limitations. |
| S511 | [Manure physical and rheological properties review (2018)](https://doi.org/10.13031/trans.12768) | Non-Newtonian and solids-dependent flow; separate slurry constitutive model, not generic clean-water hydraulics. |
| S512 | [Manure application multiple-depot routing (2020)](https://doi.org/10.3390/agronomy10101608) | Refilling at different buffer tanks and capacitated field coverage; simulated annealing and baseline comparison. |
| S513 | [Hose reel traveling irrigator optimization (2020)](https://doi.org/10.1016/j.agwat.2020.106302) | Technical, economic and environmental criteria for configuration, not direct hose trajectory solution. |
| S514 | [REopt platform](https://www.nlr.gov/reopt/about) | MILP energy system sizing and dispatch; evaluate as external oracle, not installed dependency. |
| S515 | [PyPSA repository](https://github.com/PyPSA/PyPSA) | MIT indicated; generation/storage/network dispatch, sector coupling; license and solver audit before integration. |
| S516 | [pvlib-python repository](https://github.com/pvlib/pvlib-python) | BSD-3-Clause indicated; benchmark PV model, not direct game integration. |
| S517 | [Full electric farming with on-field replenishment (2024)](https://doi.org/10.1016/j.apenergy.2024.124416) | Discrete-event multi-agent simulation of electric machinery, mobile charging, exchange and grid/PV interactions using two farms as cases. |
| S518 | [Electric tractor energy demand (2026)](https://doi.org/10.3390/agriculture16171865) | 50 kW prototype measurements for traction, PTO and hydraulics; candidate calibration data, not all equipment. |
| S519 | [Battery swapping station and grid scheduling (2026)](https://doi.org/10.1016/j.energy.2026.140779) | Coupled battery circulation and distribution-grid constraints, spatial/temporal fleet demand. |
| S520 | [Agrivoltaic design tradeoffs (2024)](https://doi.org/10.1088/1748-9326/ad2ab8) | Joint crop, water and PV models for specific climate contexts; not universal design. |
| S521 | [Agrivoltaic microclimate systematic review (2025)](https://doi.org/10.1016/j.rser.2025.115930) | Evidence on shading, microclimate and water-use variability; heterogeneous experiments, no blanket coefficient. |
| S522 | [Biogas ADM1 full-scale optimization (2024)](https://doi.org/10.1016/j.fuel.2023.129789) | Model-based analysis of feedstock and process parameters; no automatic game-to-plant control. |
| S523 | [Demand-driven biogas process model (2019)](https://pubmed.ncbi.nlm.nih.gov/31375966/) | ADM1 with feeding algorithm and varying substrate kinetics; separate gas generation from CHP dispatch. |
| S524 | [Swiss dairy refrigeration heat recovery (2025)](https://doi.org/10.15150/ae.2025.3342) | Nine-farm heat recovery study; evaluate heat-temperature level, load, storage and quality constraints. |
| S525 | [ISO 9906:2012 pump tests](https://www.iso.org/standard/41202.html) | Scope of pump acceptance testing for clean-water-like liquids; not slurry certification. Catalogue only. |
| S526 | [ISO 9261:2004 emitters](https://www.iso.org/standard/28459.html) | Emitter and emitting-pipe testing scope; confirmed 2025. Catalogue only. |
| S527 | [ISO 16075-1:2020 treated wastewater](https://www.iso.org/standard/73482.html) | Irrigation reuse project basis, soil/climate and water quality; catalogue only; not a certification standard. |
| S528 | [Grid-connected solar irrigation groundwater evidence (2026)](https://doi.org/10.1016/j.nexus.2026.100746) | Observational evidence of context-dependent groundwater response to solar and buyback incentives; do not assume cheaper energy saves water. |

## Phase XIV — maintenance, reliability and lifecycle

Reuses S07, S139, S143, S303, S379, S392–S396, S520–S521. Public documentation, selected source, abstracts and catalogue scope, not exhaustive review. Pinned source locations/line ranges are evidence receipts, not independently verified runtime behavior.

| ID | Source | Evidence and limitation |
|---|---|---|
| S529 | [GIANTS Vehicle LUADOC v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=91&class=888&version=script) | Operating time and lease hour accounting; units and actual time advancement require runtime probe. |
| S530 | [GIANTS VehicleSellingPoint LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=63&class=580&version=engine) | Workshop UI, range and own/mobile workshop flags; no verified autonomous service call. |
| S531 | [ADS pinned GPL license](https://github.com/id577/FS25_AdvancedDamageSystem/blob/9689de0a10ccbc0744c74c9e5f81c3e63b4afaa8/LICENSE) | GPLv3 text in repository; per-file review and combined derivative obligations pending. |
| S532 | [ADS telemetry source](https://github.com/id577/FS25_AdvancedDamageSystem/blob/9689de0a10ccbc0744c74c9e5f81c3e63b4afaa8/scripts/ADS_Telemetry.lua) | Selected full file: sampling and recording, transmission, drivetrain, clogging and temperatures. |
| S533 | [ADS service request source](https://github.com/id577/FS25_AdvancedDamageSystem/blob/9689de0a10ccbc0744c74c9e5f81c3e63b4afaa8/events/ADS_ServiceRequestEvent.lua#L59-L103) | Server quote and owner/state/service/opening checks; not full security, location or concurrency audit. |
| S534 | [ADS breakdown source](https://github.com/id577/FS25_AdvancedDamageSystem/blob/9689de0a10ccbc0744c74c9e5f81c3e63b4afaa8/scripts/ADS_Breakdowns.lua#L1-L160) | Selected excerpt: capability predicates, breakdown categories; full failure code not audited. |
| S535 | [EVM pinned README](https://github.com/SimuTools/FS25_ExtendedVehicleMaintenance/blob/5b341e8780564bf5e4e6596056e3c6077986b063/README.md) | Drivable machines only, service choices, workshop lock; explicit redistribution and commercial-use restrictions. |
| S536 | [EVM service event source](https://github.com/SimuTools/FS25_ExtendedVehicleMaintenance/blob/5b341e8780564bf5e4e6596056e3c6077986b063/scripts/events/EVMStartServiceEvent.lua) | Event families for service, failure and battery state; selected structural review only. |
| S537 | [EVM rights statement](https://github.com/SimuTools/FS25_ExtendedVehicleMaintenance/blob/5b341e8780564bf5e4e6596056e3c6077986b063/README.md#L240-L261) | Same README as S535, explicit all-rights-reserved and permission constraints; not independent evidence. |
| S538 | [VDTelemetry ADS adapter](https://github.com/VertexDezign/VDTelemetry/blob/462833a30f294dac071368482388554961dbcf84/vdTelemetry/src/integrations/AdvancedDamageSystem.lua) | Service intervals, temperatures, diagnostic state; rounded/display-scale values, partly internal API. |
| S539 | [Forestry Service Trailer ModHub](https://www.farming-simulator.com/mod.php?mod_id=330256&title=fs2025) | Mobile workshop and diesel/DEF; author description, service resource mechanics untested. |
| S540 | [Portable Service Kit ModHub](https://www.farming-simulator.com/mod.php?mod_id=309549) | Physical carryable toolkit and persistent placement, mobile repair/configuration; execution semantics untested. |
| S541 | [Winch Attachment ModHub](https://www.farming-simulator.com/mod.php?mod_id=332327&title=fs2025) | Advertised timber recovery equipment; not proof of safe or generic vehicle recovery. |
| S542 | [Service Workshop ModHub](https://www.farming-simulator.com/mod.php?mod_id=323895&title=fs2025) | Repair/customization/selling point described; access and service probe required. |
| S543 | [Implement Maintenance secondary listing](https://www.fs25modhub.com/implement-maintenance-v1-1-0-0/) | Discovery lead only: advertised passive implement wear, lubrication, spare parts; primary source/license not established. |
| S544 | [AI Powered End-to-End Agricultural Machinery scoping review (2026)](https://pubmed.ncbi.nlm.nih.gov/42884233/) | 147 included sources plus 11 contextual references, condition sensing/fusion and limitations; abstract only. |
| S545 | [Say and Işık, Reliability Analysis of Combine Harvesters (2010)](https://dergipark.org.tr/en/pub/tarmak/article/472246) | 14 same-model combines, 2470 records over ten years, Weibull by subsystem; limited external validity. |
| S546 | [Say and Sümer, Failure rate analyses of cereal combined drills (2018)](https://kevinpage.org/index.php/FAFT/article/view/1233) | Three years of farm records and repair-policy context; not universal failure rates. |
| S547 | [Arts et al., Fifty years of maintenance optimization (2025)](https://doi.org/10.1016/j.ejor.2024.07.002) | Review of optimization and logistics support; follow references for formulations. |
| S548 | [Zhang et al., Joint scheduling, condition-based maintenance and spare parts (2024)](https://doi.org/10.1016/j.ress.2024.110447) | Integrated degradation, jobs and ordering, rolling-mill case; no agricultural validation. |
| S549 | [Scarf et al., Joint maintenance and spare-parts inventory review (2024)](https://doi.org/10.1093/imaman/dpad020) | Integrated stocking and maintenance literature; abstract/metadata, full text screening pending. |
| S550 | [Zhang et al., Mutual production-deterioration dependencies (2025)](https://doi.org/10.1016/j.ress.2024.110679) | Coupled production/maintenance policy; candidate framework, not FS25 parameters. |
| S551 | [Zhang et al., Multi-unit scheduling and replacement thresholds (2024)](https://doi.org/10.1016/j.jmsy.2024.04.026) | Joint multi-unit degradation/maintenance and task thresholds; abstract review. |
| S552 | [Mississippi State Extension, Farm Machinery Cost Calculations](https://extension.msstate.edu/publications/farm-machinery-cost-calculations) | Individual records preferred, ASABE fallback factors, ownership and operating costs; not local/current price data. |
| S553 | [NIST Engineering Statistics Handbook, reliability MLE](https://www.itl.nist.gov/div898/handbook/apr/section4/apr412.htm) | Likelihood with censored observations and exponential failure-count/exposure estimate; assumptions matter. |
| S554 | [NASA PCoE prognostics dataset repository](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/) | Candidate method benchmark, including synthetic turbofan data; not farm calibration, rights/attribution review. |
| S555 | [ISO 17359:2018 condition monitoring](https://www.iso.org/standard/71194.html) | General machine condition monitoring, confirmed 2023; catalogue scope only. |
| S556 | [ISO 13381-1:2025 prognostics](https://www.iso.org/cms/live/live/en/sites/isoorg/contents/data/standard/08/80/88029.html) | Updated general prognostics guidance; catalogue scope, no compliance claim. |
| S557 | [ISO 55000:2024 asset management](https://www.iso.org/standard/83053.html) | Vocabulary/overview/principles across lifecycle; catalogue only. |
| S558 | [ISO 55001:2024 asset management system](https://www.iso.org/standard/83054.html) | Management system and lifecycle objectives; catalogue only. |
| S559 | [ISO/DIS 55002 edition 3](https://www.iso.org/standard/88958.html) | Draft in enquiry, not final adoption; track edition. |
| S560 | [Spatial-temporal shading with bifacial PV (2022)](https://doi.org/10.1016/j.renene.2022.03.078) | Compared vertical east/west, tracking and tilted layouts; vertical more homogeneous PAR in investigated geometry. |
| S561 | [Comparative agrivoltaic PV configurations in Europe (2023)](https://doi.org/10.1002/pip.3727) | Reference location Foulum, vertical bifacial more evenly distributed shadows; site-specific comparison. |
| S562 | [Bifacial agrivoltaic synergistic design (2022)](https://doi.org/10.1016/j.apenergy.2021.118475) | Geometry and crop microclimate interactions; midday shading may sometimes help; no universally optimal array. |

## Phase XV — industry and bidirectional digital twin (2026-11-29)

| ID | Source | Evidence and limitations |
|---|---|---|
| S563 | [Production Revamp, ModHub](https://www.farming-simulator.com/mod.php?mod_id=378044&title=fs2025) | Released 2026-10-19; configurable production and storage extensions, distribution, livestock inputs, mod-hook warnings; advertised capabilities, not runtime proof. |
| S564 | [Production Revamp pinned tree](https://github.com/Achimobil/FS25_ProductionRevamp/tree/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8) | Pinned source tree; README custom restriction, not general reuse permission. Seven selected files read. |
| S565 | [Production Revamp distribution source](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/scripts/revamp_distribution.lua#L465) | transferGoods directly mutates both inventories; no physical transport in this function. No code reuse. |
| S566 | [Production Revamp demand source](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/scripts/revamp_demand.lua) | Shared throughput, running time, recipe rate, hours left and distribution share functions; forecast baseline, not tested. |
| S567 | [Production Revamp storage source](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/scripts/revamp_storage.lua) | Hooks into storage capacity and output modes; reconcile actual installed shared capacities. |
| S568 | [Production Revamp production source](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/scripts/revamp_production.lua) | Custom production updates and storage mutations; observe actual recipes; do not apply second process model to same quantities. |
| S569 | [Production Revamp hook guard](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/scripts/revamp_hookGuard.lua) | Snapshots/checks function hooks; warning not proof of incompatibility. |
| S570 | [Production Revamp spawn event](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/scripts/events/revamp_eventSpawn.lua) | Spawn event with filltype, amount, dimensions and owner fields; verify access and receipt at runtime, not an authorization review. |
| S571 | [Production Revamp README](https://github.com/Achimobil/FS25_ProductionRevamp/blob/ba359179b36f2cf5ff3a49cb5d1e6ec89180d8a8/README.md) | Author explicitly restricts copying and republication; permission granted to existing maintainer is not general FAE permission. |
| S572 | [FS25 ConveyorBelt LuaDoc v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=646&version=engine) | getFillUnitFreeCapacity may include downstream capacity, getHasConveyorBeltLoop recursive chain detection; source docs, not live API. |
| S573 | [Palletizer, ModHub](https://www.farming-simulator.com/mod.php?mod_id=349350&title=fs2025) | Bulk-to-pallet withdrawal, hopper conveyor trigger, pallet spawn blocking; verify quantity conversion. |
| S574 | [Production Pallet Manager, ModHub](https://www.farming-simulator.com/mod.php?mod_id=376956&title=fs2025) | Configurable liters per pallet with unchanged or scaled weight; per-farm multiplayer settings; important physical-model mismatch. |
| S575 | [Electric Conveyor Belt, ModHub](https://www.farming-simulator.com/mod.php?mod_id=350252&title=fs2025) | Ground pickup to trailer, movable/towable, electric replenishment; inspect geometry and limits. |
| S576 | [Transfer Silo, ModHub](https://farming-simulator.com/mod.php?mod_id=333113&title=fs2025) | Truck/pallet/bale and train-side loading interfaces; train covers may need manual opening. |
| S577 | [Warehouse Pack, ModHub](https://www.farming-simulator.com/mod.php?mod_id=360681&title=fs2025) | Pallet, bale, bulk and liquid storage modules; advertised capacities are not measured throughput or handling geometry. |
| S578 | [Logistics Center, ModHub](https://www.farming-simulator.com/mod.php?mod_id=330699) | Walk-in facility, trigger-driven automatic shelf placement and optional direct distribution; distinguish logical and physical stock. |
| S579 | [Logistics Distribution Center, ModHub](https://www.farming-simulator.com/mod.php?mod_id=320926&title=fs2025) | Physical loading interfaces coexist with virtual distribution and a spawn-blocking animation. |
| S580 | [Autonomous forklifts comprehensive review (2026)](https://www.mdpi.com/2218-6581/15/2/30) | 122 selected papers across eight subsystem categories; most validation lab-scale; useful citation-chain seed. |
| S581 | [ADAPT autonomous forklift for construction sites (2026)](https://doi.org/10.1002/rob.70321) | Construction-site forklift localization and pallet mapping; real recordings and state estimation; not AgGateway ADAPT data standard. |
| S582 | [Vision on the Warehouse Floor (2026)](https://www.mdpi.com/2218-6581/15/10/191) | Synthetic-to-real pallet pose and real-world engagement evaluation; no FAE benchmark. |
| S583 | [MoveIt Task Constructor pick and place](https://moveit.github.io/moveit_task_constructor/tutorials/pick-and-place.html) | Staged grasp hypotheses, inverse kinematics, planning scene and motion connections; research reference, not dependency selection. |
| S584 | [Axle weights in combined routing and loading (2021)](https://doi.org/10.1016/j.ejtl.2021.100043) | Static load reaction constraints for trucks/trailers, check after every placement; candidate comparison. |
| S585 | [Pallet loading with practical constraints (2020)](https://doi.org/10.1016/j.ejor.2020.04.053) | 3D packing, support/load bearing, sequencing, weight constraints, column generation and SOCP; benchmark candidates. |
| S586 | [Constraints in container loading review (2013)](https://doi.org/10.1016/j.ejor.2012.12.006) | Practical constraints beyond volume filling; full screening pending. |
| S587 | [Pallet loading formulations survey (2025)](https://doi.org/10.1080/00207543.2025.2566955) | Packing objectives and stable robotic palletization; survey seed. |
| S588 | [3D case picking with practical constraints (2023 online)](https://doi.org/10.1111/itor.13421) | Joint picking routes, packing, vertical support and strength; evaluate against separated heuristic. |
| S589 | [Flexible job shop review (2024)](https://doi.org/10.1016/j.ejor.2023.05.017) | Scheduling variants, alternative objectives and solver methods; open access review. |
| S590 | [Flexible job shop with transport resources (2024)](https://doi.org/10.1016/j.ejor.2023.07.036) | Integrated transport-resource scheduling; extended disjunctive graph and tabu-search benchmarks. |
| S591 | [Blocking assembly job shop and restricted material handling (2026)](https://www.mdpi.com/2076-3417/16/11/5343) | Finite buffers and synchronized assembly; bi-objective formulation; test buffer semantics. |
| S592 | [Integrated crane/truck scheduling review (2023)](https://doi.org/10.1016/j.cie.2023.109149) | Container terminal integrated handling, transport and storage; citation chain. |
| S593 | [Joint quay crane and yard truck scheduling (2015)](https://doi.org/10.1016/j.ijpe.2014.09.028) | Precedence, blocking, crane interference and margins; compare against independent stage scheduling. |
| S594 | [Joint crane/truck energy scheduling (2015)](https://doi.org/10.1016/j.eswa.2014.11.016) | Integrated energy and scheduling objective; terminal simulation benchmark candidate. |
| S595 | [Warehouse order picking review (2007)](https://doi.org/10.1016/j.ejor.2006.07.009) | Layout, slotting, routing, order batching and zoning; classic reference, not current exhaustive survey. |
| S596 | [Bulk solid transfer chute continuum and DEM (2019)](https://doi.org/10.1016/j.ces.2019.115197) | Continuum and discrete-element methods compared with qualitative industrial observations; not game physics. |
| S597 | [Robust crane input shaping and LQR (2026)](https://doi.org/10.1016/j.ymssp.2026.114814) | Payload sway and parameter uncertainty; test applicability to suspended-load models, not all forestry cranes. |
| S598 | [ISA-95 / IEC 62264 overview](https://www.isa.org/standards-and-publications/isa-standards/isa-95-standard) | Manufacturing operations/business integration; concept reference only. |
| S599 | [ISA-88 batch control overview](https://www.isa.org/standards-and-publications/isa-standards/isa-88-standards) | Equipment, recipes, procedures and batch records; full normative review pending. |
| S600 | [GS1 EPCIS 2.0 standard](https://ref.gs1.org/standards/epcis/2.0.0/) | Transformation events link input and output objects; use as export candidate, not second inventory. |
| S601 | [Agricultural digital twins: systematic modeling review (2026)](https://doi.org/10.1016/j.atech.2026.102283) | Screened 6968 records to 62 studies; fragmented architecture, limited integration and validation; new research track. |
| S602 | [Digital twins in agriculture and forestry review (2024)](https://doi.org/10.3390/s24103117) | Open-field, livestock and forestry maturity/evidence; cross-domain synthesis seed. |
| S603 | [Broadacre digital twin systematic review (2026)](https://doi.org/10.1016/j.atech.2026.102394) | 118 publications; climate risk, ecology, interoperability and field validation gaps. |
| S604 | [NIST digital twin credibility (2022)](https://www.nist.gov/publications/credibility-consideration-digital-twins-manufacturing) | Lifecycle verification, validation and uncertainty quantification; scope manufacturing. |
| S605 | [NIST digital twin workshops report (2026)](https://doi.org/10.6028/NIST.IR.8620) | Interoperability, VVUQ, cybersecurity and readiness; manufacturing reference. |
| S606 | [ISO 23247-1:2021 preview](https://gso-sims-preview-doc-aws.s3-eu-west-1.amazonaws.com/iso-23247-1-2021-en.html) | Manufacturing twin framework, observable elements and exchange principles; not farm standard or certification. |
| S607 | [ISO/AWI 23247-7 commissioning](https://www.iso.org/standard/94859.html) | Work item under development as of 2026; not final normative requirement. |
| S608 | [Hesse official open geodata](https://hvbg.hessen.de/geoinformation/open-data) | DGM1, DOM1, orthophotos, LOD2 and selected non-personal cadastral data access; check dataset rights and currency; not actual farm import. |
| S609 | [Hesse DGM1 dataset](https://opendata.hessen.de/de/dataset/atkis-dgm-1) | 1 m elevation grid; not necessarily vertical accuracy or current site survey. |
| S610 | [WOFOST ensemble Kalman assimilation (2024)](https://doi.org/10.1016/j.compag.2024.108822) | Remote sensing assimilation for field maize yield forecasting; candidate for independent real-twin calibration, crop/region transfer not guaranteed. |
| S611 | [Functional Mock-up Interface](https://fmi-standard.org/) | Published FMI 3.0.2 package listed; simulation model exchange/co-simulation/scheduled execution; pin releases and sandbox executable FMUs. |

## Phase XVI — specialty agriculture, sensing and environment

Public documentation, descriptions, metadata and selected abstracts screened 2026-11-29. Related references are grouped as evidence families; no comprehensive literature or installed-game audit.

| ID | Source | What it establishes / limitation |
|---|---|---|
| S612 | [Precision Farming 3.0 official release announcement](https://www.farming-simulator.com/newsArticle.php?country=si&lang=en&news_id=613) | Official 2025 announcement describes tramlines, catch crop rewards, PWM; same source family as S08, not independent evidence. |
| S613 | [Precision Farming current ModHub listing](https://www.farming-simulator.com/mod.php?mod_id=318936&title=fs2025) | Lists retrofit WeedSeeker2, variable rate control and equipment; version 1.5.1.0 shown on retrieved listing; no runtime validation. |
| S614 | [GIANTS ExtendedSprayer LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=666&version=engine) | Documented nitrogen offsets, exact-amount and precision spraying checks; discover installed provider before control. |
| S615 | [GIANTS ExtendedSprayerEffects LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=667&version=engine) | Source removes manual section action registration in auto-control branch, associates effects with sections; visuals are not application receipts. |
| S616 | [GIANTS PlaceableVine LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=769&version=script) | Vine segment lifecycle, fruit type, growth checks, prepare and harvest functions; direct calls are not authorized physical operations by themselves. |
| S617 | [GIANTS PlaceableGreenhouse LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=727&version=engine) | Plant placements and visual stages tied to production events; not proof of physiological climate simulation. |
| S618 | [GIANTS PlaceableBeehive LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=709&version=engine) | Influence implementation is quadratic in normalized distance (despite linear wording in docs), cut off outside radius; separate honey production and time adjustment. |
| S619 | [GIANTS Mulcher LUADOC](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=701&version=script) | Fruit requirements, weed replacement integration and stone-dependent wear; no promise arbitrary weed removal. |
| S620 | [Beans and Alpacas launch announcement](https://www.farming-simulator.com/newsArticle.php?campaignIndex=0&country=gb&lang=en&news_id=716) | October 27 2026 release; coffee/banana plant health, fungicide, manual banana harvest, rails, dry/rainy seasons; same official family as earlier DLC entries. |
| S621 | [GIANTS banana cultivation preview](https://farming-simulator.com/newsArticle.php?campaignIndex=10&country=gb&lang=en&news_id=700) | Native row layout, harvest, washing, transport, regrowth; official preview not installed verification. |
| S622 | [GIANTS Catuaí production preview](https://www.farming-simulator.com/newsArticle.php?campaignIndex=7&country=gb&lang=en&news_id=699) | Banana and coffee product recipes and new construction materials; test DLC adapters legally. |
| S623 | [Auto Grove ModHub](https://www.farming-simulator.com/mod.php?mod_id=371695&title=fs2025) | Author describes whole-field vines, olives, coffee and rice layout and native placeables; test ownership, terrain and geometry; not code reuse permission. |
| S624 | [Orchards and Greenhouses ModHub](https://www.farming-simulator.com/mod.php?mod_id=346995&title=fs2025) | Orchards are production points; water/fertilizer/compost and fruit output; separate from per-tree robotics. |
| S625 | [Hydroponics Greenhouse ModHub](https://www.farming-simulator.com/mod.php?country=se&filter=console&lang=en&mod_id=306035) | Water/fertilizer recipe and advertised production multiplier; not a nutrient solution or climate model. |
| S626 | [Multi Greenhouse Pack ModHub](https://www.farming-simulator.com/mod.php?filter=console&mod_id=376383&title=fs2025) | Multiple abstract production recipes, fertilizer conversions and parallel lines; material semantics and compatibility need testing. |
| S627 | [Deep Tillage No Weeds After Sowing ModHub](https://www.farming-simulator.com/mod.php?mod_id=376635) | Author describes server-side weed removal on cultivated ground after sowing; potential effect conflict; no proof of real agronomy. |
| S628 | [Neighbors On The Fields ModHub](https://www.farming-simulator.com/mod.php?mod_id=352835) | NPC fieldwork with disappearing harvested crop and automatic refill; distinguish ambient actors from conserved logistics; contracting follow-up. |
| S629 | [Autonomous robotic pruning in orchards and vineyards review (2025)](https://doi.org/10.1016/j.atech.2025.101283) | Pruning perception, manipulation, diverse canopies; review not universal operational performance. |
| S630 | [Automated apple harvesting robot field evaluation (2023 online)](https://doi.org/10.1002/rob.22268) | Reported 82.4% vs 65.2% success at two orchards with differing canopy structure; approximate 6 s cycle in study, not transferable to FS. |
| S631 | [Dual-arm robotic apple harvesting (2024)](https://doi.org/10.1016/j.compag.2024.109586) | Coordinated manipulator planning and orchard trial; not direct vehicle adapter. |
| S632 | [Robotic weeding modalities review (2026)](https://doi.org/10.3390/s26102925) | Separates sensing and actuation; timing, geometry, soil, selectivity and plant damage matter. |
| S633 | [Hybrid robotic weeding systematic review (2026)](https://doi.org/10.3390/agronomy16191928) | 109 eligible studies from 248 identified; heterogeneous maturity, stronger field evidence for mechanical-chemical than mechanical-laser integration; no universal ranking. |
| S634 | [Mechanical weeding technology review (2024)](https://doi.org/10.3389/fpls.2024.1361002) | Crop detection, implement types and working performance; reference for candidate operation models. |
| S635 | [Precision smart sprayer dye-based field evaluation (2026)](https://doi.org/10.1007/s11119-026-10425-7) | Links detection, tracking, independent nozzles and field deposition; small plot, not general crop treatment recommendations. |
| S636 | [CropAndWeed dataset AIT record (2023)](https://publications.ait.ac.at/en/datasets/cropandweed-dataset/) | 74 species, over 8k images and about 112k instances, masks and stems; dataset not downloaded. |
| S637 | [CropAndWeed license](https://github.com/cropandweed/cropandweed-dataset/blob/main/LICENCE) | Noncommercial, no dataset redistribution, commercial derivative restrictions; obtain permission before use in donation-supported release; license wording also contains unrelated dataset name. |
| S638 | [PhenoBench paper (2024)](https://doi.org/10.1109/TPAMI.2024.3419548) | Plant and leaf instance segmentation and unseen field benchmark; candidate real-perception evaluation. |
| S639 | [PhenoBench dataset](https://www.phenobench.org/dataset.html) | Pixel masks, visibility and instance annotations; inspect data rights and exact version before acquisition. |
| S640 | [Autonomous Greenhouse Challenge second edition dataset (2020)](https://doi.org/10.4121/uuid:88d22c60-21b3-4ea8-90db-20249a5be2a7) | CC0 listed; six compartments including grower reference, tomato climate/irrigation/resources; no dataset acquired, note site and crop specificity. |
| S641 | [GreenLight platform (2025)](https://doi.org/10.5281/zenodo.17590755) | Dynamic greenhouse and crop models, linked 2020 lighting/heat research; inspect code/data license and validate model version. |
| S642 | [Greenhouse supervisory MPC (2020)](https://doi.org/10.1109/ACCESS.2020.3037222) | Water-energy-crop photosynthesis optimization with external weather uncertainty; reference, not selected controller. |
| S643 | [IPM Decisions model integration (2026)](https://doi.org/10.1093/insilicoplants/diag006) | Model catalogue for different crops, pests and regions; provider pattern and provenance; not real treatment permission. |
| S644 | [MISFITS disease forecasting (2022)](https://www.sciencedirect.com/science/article/pii/S0301479722009380) | Nine regional services, phenology and weather-based grape downy mildew risk prediction; scope-specific, not a prescription. |
| S645 | [Diversification second-order meta-analysis (2020)](https://doi.org/10.1126/sciadv.aba1715) | 98 meta-analyses and 5160 studies in review; context-dependent ecological outcomes, not universal bonuses. |
| S646 | [InVEST crop pollination model](https://storage.googleapis.com/releases.naturalcapitalproject.org/invest-userguide/latest/croppollination.html) | Wild pollinator nesting, seasonal floral resources, distance, guilds and crop dependence; index not measured abundance or guaranteed yield. |
| S647 | [USDA NRCS RUSLE2](https://www.nrcs.usda.gov/resources/tech-tools/water-erosion-rusle2) | Rill/interrill erosion from rainfall/runoff; not gully erosion or detailed flood simulation; database context matters. |
| S648 | [IPCC 2019 refinement AFOLU volume 4](https://www.ipcc-nggip.iges.or.jp/public/2019rf/vol4.html) | Inventory methodology for land, livestock, manure, N2O and soil carbon; use with 2006 guidelines and corrections, not certified farm footprint. |
| S649 | [Optical sensor variable-rate maize nitrogen meta-analysis (2026)](https://doi.org/10.1007/s11119-026-10447-1) | 25 studies, 235 paired comparisons; context-dependent N use and economic outcomes; not a fertilizer rate recommendation. |
| S650 | [Digital agriculture economic and environmental review (2024)](https://doi.org/10.1016/j.atech.2024.100441) | 136 papers and 28 documents; maps, guidance, controlled traffic and variable-rate methods; heterogeneity prevents universal savings assumptions. |


## Phase XVII — economics, contracts and commercial operations

| ID | Source | What it establishes / limitation |
|---|---|---|
| S651 | [FS25 Community LUADOC AbstractMission](https://umbraprior.github.io/FS25-Community-LUADOC/script/Missions/AbstractMission/) | Community mirror shows server settlement at dismiss and reward deductions; corroborate with exact installed engine, no direct calls or code reuse. |
| S652 | [GIANTS FarmlandManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=25&class=214&version=engine) | Ownership and access queries; land title is not a universal permission for every operation. |
| S653 | [Better Contracts ModHub](https://www.farming-simulator.com/mod.php?country=us&lang=en&mod_id=307829) | Published v1.3.0.7 description: generation, sort, optional completion, exclusions and discounts; exact installed version needed. |
| S654 | [Better Contracts repository](https://github.com/mmtrx/fs25_bettercontracts) | GPL-3.0 declared; source adapter candidate, not approved dependency. |
| S655 | [Better Contracts main source inspection](https://github.com/mmtrx/FS25_BetterContracts/blob/main/betterContracts.lua) | Moving main branch: config for reward/lease/mission limits, penalty, delivery fractions; price and extra kept harvest estimate. No pinned commit or runtime audit. |
| S656 | [Supply and Transport Contracts ModHub](https://www.farming-simulator.com/mod.php?mod_id=311954&title=fs2025) | Fixed price/reward, delivery deadline, missing product cost; changelog illustrates game-update risk. |
| S657 | [Invoices ModHub](https://www.farming-simulator.com/mod.php?country=au&lang=en&mod_id=353530) | Farm-to-farm invoice proposals, status, adjustable prices and VAT; physical consumables must be ejected; provider owns transfers. |
| S658 | [Invoices repository documentation](https://github.com/Squallqt/FS25_Invoices/blob/main/README.md) | Author-described work units, products, vehicle and consumable transfers on payment, save/MP sync and integration with Red Tape. No license grant assumed. |
| S659 | [Invoices Production Sales ModHub](https://farming-simulator.com/mod.php?mod_id=373258&title=fs2025) | Offered quantities limited by physical stock; paid bulk loading/pallet ownership transfer and grouped paid invoices; requires Invoices >=1.2. |
| S660 | [Invoice VAT Account ModHub](https://www.farming-simulator.com/mod.php?mod_id=373914&title=fs2025) | Selectable farm receives tax amount; conflicts with assumptions that VAT is always an external sink. |
| S661 | [Red Tape ModHub](https://www.farming-simulator.com/mod.php?country=us&lang=en&mod_id=343291) | Optional simulated schemes, policy, taxes and fines; not actual jurisdiction law. |
| S662 | [Farm Reputation ModHub](https://www.farming-simulator.com/mod.php?mod_id=367320) | Requires Better Contracts; per-counterparty progression and delayed bonuses; installed rules authoritative. |
| S663 | [Farm Reputation repository](https://github.com/Narbenstahl/FS25_FarmReputation) | All Rights Reserved described; no modification/redistribution without permission. Integration behavior only. |
| S664 | [Custom Used Market ModHub](https://www.farming-simulator.com/mod.php?mod_id=374002&title=fs2025) | Server-side configurable offer generation and expiry; purchase must revalidate current offer. |
| S665 | [Rent Your Field ModHub](https://www.farming-simulator.com/mod.php?mod_id=356641) | Simulated lease receipts, duration and early-exit penalties; observe access and land effects separately. |
| S666 | [Buy Leased Equipment ModHub](https://www.farming-simulator.com/mod.php?mod_id=374956&title=fs2025) | Time/hour-dependent purchase discount; do not hardcode generic lease rules. |
| S667 | [Extended Leasing ModHub](https://www.farming-simulator.com/mod.php?country=us&lang=en&mod_id=303054&title=fs2025) | Return condition/cleaning costs and deposit refund; coordinate with maintenance effects. |
| S668 | [EU Farm Sustainability Data Network](https://agriculture.ec.europa.eu/data-and-analysis/farm-structures-and-economics/fsdn_en) | Harmonized farm economic data aggregated by size, region and farm type; sustainability scope expanding, not farm-specific data. |
| S669 | [USDA ERS Farm Sector Income and Finances](https://ers.usda.gov/topics/farm-economy/farm-sector-income-finances) | US farm-sector receipts, income, wealth and ratios; aggregate scope, separate business-level calibration. |
| S670 | [USDA ERS commodity costs and returns](https://www.ers.usda.gov/data-products/commodity-costs-and-returns) | Regional/crop/livestock economic series; forecasts labeled separately. |
| S671 | [USDA ERS commodity cost methodology](https://www.ers.usda.gov/data-products/commodity-costs-and-returns/documentation) | Crop production accounts exclude marketing/storage; paid and imputed costs distinguished; reconcile before combining. |
| S672 | [USDA ERS financial ratios](https://www.ers.usda.gov/data-products/farm-income-and-wealth-statistics/documentation-for-the-farm-sector-financial-ratios) | Profitability, liquidity and efficiency metrics require consistent accounting and unpaid labor basis. |
| S673 | [Iowa State machinery cost calculator](https://www.card.iastate.edu/tools/ag-decision-maker/farm-machinery-costs/machinery_cost_calculator.htm) | Capital recovery, taxes, insurance, housing, fuel, repairs and labor; parameter assumptions are not universal. |
| S674 | [Iowa State partial budgeting](https://www.extension.iastate.edu/AGDm/wholefarm/html/c1-50.html) | Compare incremental income and costs including noncash labor/depreciation; independent methodological reference. |
| S675 | [Iowa State cash flow budgeting](https://www.extension.iastate.edu/AGDM/wholefarm/html/c3-15.html) | Operational calendar and expected timing of payments; separate from accrual profitability. |
| S676 | [FAOSTAT agricultural producer prices dataset](https://data.fao.org/catalog/dataset/47c17894-8ca1-4bd0-ba4d-6078e919e9b1) | Producer prices in local currencies/t and USD/t; CC-BY-4.0 listed, revision-specific metadata; no observations imported. |
| S677 | [FAO prices definitions](https://www.fao.org/prices/en) | Farm-gate vs wholesale vs retail basis differs; do not silently mix delivered and ex-farm prices. |
| S678 | [UNIDROIT FAO IFAD contract farming guide overview](https://www.unidroit.org/instruments/contract-farming/overview/) | Lifecycle, parties, obligations, nonperformance, remedies, duration and disputes; not legal advice or jurisdiction-complete. |
| S679 | [FAO contract farming FAQ](https://www.fao.org/in-action/contract-farming/about/frequently-asked-questions/en) | Quantity, quality, delivery, pricing and payment terms; contract schema candidates. |
| S680 | [Rockafellar and Uryasev CVaR optimization](https://doi.org/10.21314/jor.2000.038) | Tail-loss optimization framework; probability assumptions and calibration required. |
| S681 | [Asaduzzaman two-stage stochastic crop planning (2026)](https://ganit.bdmathsociety.org/article/?id=564) | Scenario-based resource allocation and recourse; abstract screen only, not reproduced. |
| S682 | [OECD FAO Agricultural Outlook 2026–2035 methodology](https://www.oecd.org/en/publications/oecd-fao-agricultural-outlook-2026-2035_47874669-en/full-report/methodology_4c323de7.html) | Global model-consistent conditional baseline, expert assumptions and partial stochastic analysis; no local sell-time oracle. |
| S683 | [USDA Risk Management Agency Summary of Business](https://www.rma.usda.gov/summary-business) | US insurance history by crop/region/program; not transferable coverage or pricing. |
| S684 | [GIANTS PlaceableTrainSystem v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=765&version=engine) | Native sellGoods uses amount accepted by station and removes accepted fill amount from rail vehicle; no fake delivery. |
| S685 | [GIANTS EnvironmentalScore v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=31&version=script) | Native economic effects hook sales and add revenue adjustment; do not apply environmental bonus twice. |
| S686 | [Iowa State farm decision tools](https://www.extension.iastate.edu/AGDM/decisiontools.html) | Lease arrangement, partial budgets and land-use decision tools; screen individual models before implementation. |


## Phase XVIII — forestry

| ID | Source | What it establishes / limitation |
|---|---|---|
| S687 | [GIANTS FS25 TreePlantManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=58&class=559&version=script) | Species and stages, server/client split-shape mapping, hourly growth, deletion cleanup; console cheats are not physical work. |
| S688 | [GIANTS FS25 TreeSaw v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=815&version=script) | Vehicle saw geometry and timer; distinct from handheld chainsaw, normal actuation needs runtime probe. |
| S689 | [GIANTS FS25 YarderTowerHUDExtension v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=31&class=401&version=engine) | HUD for tower, player, carriage and loading state; not cable mechanics or control API. |
| S690 | [FS25 Forestry Helper ModHub v1.0.0.6](https://www.farming-simulator.com/mod.php?country=au&lang=en&mod_id=305793) | Length and approximate weight assistance; weight mode unavailable in multiplayer; quality indications provider-specific; not independent grade measurement. |
| S691 | [FS25 LumberJack ModHub v1.1.2.0](https://www.farming-simulator.com/mod.php?mod_id=303889&title=fs2025) | Optional cut-anywhere, accelerated cuts, stump shredding, super strength and deletion; explicit shortcut provider, not a physical baseline. |
| S692 | [Skogforsk StanForD official landing page](https://www.skogforsk.se/english/projects/stanford/) | XML schemas for logging production, monitoring, machine data and draft regeneration; use earlier S358 for schema index; verify version and license. |
| S693 | [Eng and Daellenbach forest outturn optimization (1985)](https://doi.org/10.1287/opre.33.2.459) | Stand-level supply/demand-constrained bucking via column generation and dynamic programming; abstract screen, not reproduced. |
| S694 | [GIS-based sustainability of forwarding in central Italy (2020)](https://doi.org/10.3390/su12145716) | Three study areas, GNSS observed routes and GIS design of strip roads; transfer needs soil/site calibration. |
| S695 | [Skogforsk LiDAR-based forwarding study (2014)](https://www.skogforsk.se/contentassets/5e2aa98205a5416899b20eafe6872ba9/proceedings-manuscript-oscar14.pdf) | DTM and depth-to-water route input, no-go areas, timber locations and landing alternatives; abstract/search extract only, not full PDF appraisal. |
| S696 | [Böhm and Kanzian cable yarding review (2023)](https://doi.org/10.1080/14942119.2022.2153505) | Work-cycle productivity models for cable extraction; not engineering approval for anchors, loads or slopes. |
| S697 | [US Forest Service Forest Vegetation Simulator](https://research.fs.usda.gov/pnw/products/dataandtools/forest-vegetation-simulator-fvs) | Geographically calibrated growth model variants; not interchangeable with FS growth or global predictions. |
| S698 | [Forest Vegetation Simulator public repository](https://github.com/USDAForestService/ForestVegetationSimulator) | Individual-tree distance-independent growth and treatment model family; external baseline, no build or license audit. |
| S699 | [GIANTS legacy WoodHarvester documentation](https://gdn.giants-software.com/documentation_scripting.php?category=70&class=3531&version=script) | Legacy reference only: cut and delimb callbacks, attached split shape; NOT version-matched FS25 evidence; verify actual FS25 class. |


## Phase XVIII — biomimetics

| ID | Source | What it establishes / limitation |
|---|---|---|
| S700 | [ISO 18458:2015 biomimetics methodology](https://www.iso.org/standard/62500.html) | Terminology, method and limitations of transfer; catalogue abstract only, no conformity claim. |
| S701 | [ISO 18457:2016 biomimetic materials](https://www.iso.org/standard/62499.html) | Biological structures, surfaces, materials and characterization; catalogue abstract only. |
| S702 | [ISO 18459:2015 structural optimization](https://www.iso.org/standard/62501.html) | Linear static and fatigue structural problems; not generic nonlinear machine safety verification. |
| S703 | [ISO TC 266 catalogue](https://www.iso.org/committee/652577/x/catalogue/p/0/u/1/w/0/d/0) | Additional ontology/TRIZ and development projects; distinguish drafts/reports and published standards. |
| S704 | [Bio-inspired robots and structures in agriculture review (2022)](https://pubmed.ncbi.nlm.nih.gov/35735585/) | Review of agricultural soft robots, swarms and applications; no common quantified deployment benefit. |
| S705 | [Xu et al. soil-engaging components review (2024)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11201693/) | Mole/dung beetle geometry, movement, surfaces, adhesion, draft and wear; heterogeneous test regimes; example disc result 28.7% draft decrease at 1 km/h in indoor soil bin. |
| S706 | [Isava and Winter RoboClam experiment (2016)](https://doi.org/10.1115/1.4034218) | Submerged granular medium contraction timescale and mechanical tests; no direct transfer to dry field tillage. |
| S707 | [Isava and Winter razor-clam-inspired dry soil (2016)](https://doi.org/10.1016/j.ijnonlinmec.2015.12.005) | Dry granular mechanics and transient stress state; separately validate moisture, scale and tool effects. |
| S708 | [Soft robotics for farm to fork (2024)](https://doi.org/10.1088/1748-3190/ad2084) | Topical review on agricultural soft robotics; bibliographic/abstract screen, not full-text appraisal. |
| S709 | [Damage-less fruit grasping systematic review (2025)](https://doi.org/10.1002/rob.70021) | Visual/tactile feedback, end effectors, handling injury across pre/post-harvest; open challenges. |
| S710 | [Soft grippers in agricultural harvesting review (2025)](https://doi.org/10.3390/machines13010055) | Actuation and structure alternatives; stiffness and payload limits. |
| S711 | [Fruit harvesting end-effectors review (2026)](https://doi.org/10.3390/s26113382) | Crop-dependent rigid, soft, suction and combined modes; stage-specific separation and field deployability. |
| S712 | [Dorigo and Gambardella ant colony system (1997)](https://doi.org/10.1109/4235.585892) | Distributed search heuristic for TSP; does not establish safe multi-robot traffic or superiority to modern routing baselines. |
| S713 | [Bonabeau et al. fixed response thresholds (1998)](https://doi.org/10.1006/bulm.1998.0041) | Task-associated stimulus and heterogeneous thresholds; biological model, not a fleet benchmark. |
| S714 | [Theraulaz et al. threshold reinforcement (1998)](https://doi.org/10.1098/rspb.1998.0299) | Variable threshold specialization and perturbation; adaptive mechanisms with hysteresis risk. |
| S715 | [Tero et al. adaptive network design (2010)](https://doi.org/10.1126/science.1177894) | Physarum cost-efficiency-fault-tolerance tradeoff; mathematical model, not general network design optimality. |
| S716 | [Werfel et al. termite-inspired collective construction (2014)](https://doi.org/10.1126/science.1245842) | Local sensing and generated rules under restricted construction assumptions, three prototype robots; not generic civil engineering. |
| S717 | [King et al. termite mound ventilation (2015)](https://doi.org/10.1073/pnas.1423242112) | Measured diurnal flow reversal with geometry/thermal mass/porosity; species/site conditions, not universal passive HVAC sizing. |
| S718 | [Egelhaaf and Lindemann insect path integration review (2025)](https://doi.org/10.1007/s00359-025-01734-9) | Direction and distance integration, optic flow evidence; biological cues not guaranteed observable on field or FS. |
| S719 | [Agricultural multirobot systems review (2022)](https://www.sciencedirect.com/science/article/pii/S0168169922006457) | Platforms, control and agricultural subtasks; field deployment challenges, not a proof of swarm superiority. |
| S720 | [Swarm robotics area coverage survey (2024)](https://doi.org/10.3390/a17010003) | Algorithm and hardware literature, 2015–22; compare non-swarm coverage methods. |
| S721 | [Arboreal ant trail repair (2018)](https://www.nature.com/articles/s41598-018-27160-3) | Field-parameterized distributed trail maintenance and repair graph; limited biological graph scope, not game navigation permission. |
| S722 | [Terrestrial bioinspired robots review (2026)](https://pmc.ncbi.nlm.nih.gov/articles/PMC13766479/) | Six locomotion modes and dimensionless comparison; heterogeneous lab/field readiness. |


## Phase XIX — aquaculture, marine and offshore

| ID | Source | What it establishes / limitation |
|---|---|---|
| S723 | [GIANTS Highlands Fishing detailed preview](https://www.farming-simulator.com/newsArticle.php?country=ca&lang=en&news_id=643) | Official description: feed manufacturing, juvenile boxes, cargo vessels and crane or forklift/ramp loading, offshore farms and land ponds. Preview, not runtime probe. |
| S724 | [Fish Farming ModHub](https://www.farming-simulator.com/mod.php?mod_id=311892) | Author describes placeable production recipe, fish crates and cold storage, no validated biological model or API. |
| S725 | [Rheinländer ModHub map](https://www.farming-simulator.com/mod.php?mod_id=336628&title=fs2025) | Author describes AI ship traffic, industrial port, ferry and train; actual controllability and transfer semantics unverified. |
| S726 | [FAO/Eurofish recirculation guide (2022)](https://aquaculture.ec.europa.eu/knowledge-base/guidelines/guide-recirculation-aquaculture-introduction-new-environmentally-friendly) | Official catalogue of technical guide: water treatment and recirculation management. Full guide not appraised. |
| S727 | [FAO aquaponic food production (2014)](https://www.fao.org/family-farming/detail/en/c/1743021/) | Technical manual catalogue: fish, plants, bacteria, nitrogen cycle and system types; full manual not reviewed. |
| S728 | [FAO aquaponic management](https://www.fao.org/family-farming/detail/en/c/1617686/) | Ecosystem management across the production cycle; no generic species setpoints. |
| S729 | [FAO sustainable aquaculture guidelines (2025)](https://www.fao.org/guidelines-sustainable-aquaculture/) | International policy guidance; not statutory permissions or certification. |
| S730 | [FAO GSA publication catalogue](https://www.fao.org/guidelines-sustainable-aquaculture/resources/) | New research leads including coastal marine spatial planning and solar-powered cold chains; individual documents not reviewed. |
| S731 | [Martin et al. process-based oxygen forecasts (2026)](https://doi.org/10.3390/w18131618) | Mass balance with recent observed coefficients; authors explicitly use idealized measured future inputs; variable aeration reduces performance. |
| S732 | [Nakadomari et al. renewable-integrated RAS (2026)](https://doi.org/10.1016/j.seta.2026.105029) | Coupled aerator scheduling and electrical constraints with measured calibration; reported benefits specific to study design. |
| S733 | [Zhou et al. oxygen dynamics and adaptive PID (2022)](https://doi.org/10.1016/j.compag.2021.106583) | Mechanistic oxygen dynamics calibrated in breeding system; adaptive controller compared in simulation. |
| S734 | [Chai et al. circadian oxygen model and gain scheduling (2024)](https://doi.org/10.1016/j.compag.2024.109515) | Biological demand periodicity and gain-scheduling MPC; compare simpler baselines and species/site transfer. |
| S735 | [Yang et al. multiobjective aquaponic nonlinear MPC (2026)](https://www.sciencedirect.com/science/article/pii/S0144860926001111) | Study compares tracking, energy and feedback bias correction in aquaponic DO; no independent reproduction. |
| S736 | [Nutrient retention in IMTA review (2021)](https://doi.org/10.1111/raq.12645) | Open- and closed-water retention variability and conceptual species compartments; avoid assuming universal removal efficiency. |
| S737 | [Closing marine nutrient cycles review (2022)](https://doi.org/10.1111/raq.12781) | IMTA, biofloc and marine aquaponics; commercial limitations, not zero discharge proof. |
| S738 | [Shrimp-centered IMTA evidence review (2026)](https://doi.org/10.1155/are/7035354) | 65-study synthesis; conditional nutrient reduction, possible increases from excretion/biodeposition. |
| S739 | [Fossen marine craft model](https://fossen.biz/html/marineCraftModel.html) | Marine dynamics equations incl. relative velocity/current, damping and external disturbance; distinct from road vehicle dynamics. |
| S740 | [Fossen Python Vehicle Simulator](https://www.fossen.biz/pythonVehicleSim/) | Candidate external simulator for ships, USVs and AUVs; source/license/build/benchmark not audited. |
| S741 | [Aquaculture service fleet design (2022)](https://link.springer.com/article/10.1007/s10499-022-00974-9) | Heterogeneous vessels and location-dependent metocean availability; simulation case study, not game results. |
| S742 | [Lianes et al. aquaculture service vessel routing (2021)](https://doi.org/10.1016/j.cor.2021.105316) | Time-dependent prize-collecting routing, synchronized operations and time windows; model and ALNS comparison. |
| S743 | [IHO S-100 standards in force](https://iho.int/en/s-100-standards-in-force-0) | Version and effective-date catalogue; S-101 charts and S-102 depth; no full standards conformance audit. |
| S744 | [IHO S-100 geospatial register](https://registry.iho.int/document/list.do) | S-104 water level, S-111 current, S-124 warnings, S-129 clearance and S-131 harbor information; check individual versions and use. |
| S745 | [IMO COLREG convention](https://www.imo.org/en/about/conventions/pages/colreg.aspx) | Collision regulation scope; not reducible to shortest-path priority or game traffic rules. |
| S746 | [IMO CSS Code](https://www.imo.org/en/ourwork/safety/pages/css-code.aspx) | Cargo securing principles and ship motions; no real stowage approval. |
| S747 | [IMO/ILO/UNECE CTU Code](https://www.imo.org/en/ourwork/safety/pages/ctu-code.aspx) | 2014 nonmandatory intermodal packing and securing guidance; check revisions. |
| S748 | [IMO MASS FAQ](https://www.imo.org/en/mediacentre/hottopics/pages/autonomous-shipping.aspx?trk=public_post_comment-text) | May 2026 nonmandatory code, effective 1 July 2026, generally SOLAS cargo ships; small craft and local rules separate. |
| S749 | [IMO Cape Town Agreement entry into force announcement](https://www.imo.org/en/mediacentre/pressbriefings/pages/cape-town-agreement-global-treaty-fishing-vessel-safety-enter-into-force-2027.aspx) | Fishing vessel treaty entry into force in 2027; applies to qualifying vessels, not every aquaculture boat. |
| S750 | [WOAH aquatic standards update (2025)](https://www.woah.org/en/woah-standards/) | Official aquatic health code and diagnostic manual update notice; latest edition and chapters require separate applicability review. |
| S751 | [ASC Farm certification programme](https://programme-centre.asc-aqua.org/farm-v1/) | Voluntary standard edition/effective-date catalogue; v1.1 effective February 2027, not already effective November 2026. |
| S752 | [Zhai et al. fish lateral line sensing review (2021)](https://doi.org/10.1007/s42235-021-0034-y) | Flow and pressure sensing arrays and feedback; compare independent sensors and adverse conditions. |
| S753 | [Distributed flow estimation with artificial lateral line (2015)](https://doi.org/10.1088/1748-3190/10/2/025002) | Prototype flow estimation and station-holding study; not generic underwater navigation or vehicle safety. |
| S754 | [Yan et al. fish-like robots review (2026)](https://doi.org/10.3390/biomimetics11090630) | Task-dependent morphology, compliance, sensing and propulsion comparisons; heterogeneous evidence does not prove superiority. |

## Phase XX — municipal services and protected play

| ID | Source | Evidence and limitations |
|---|---|---|
| S755 | [Kommunal Services ModHub](https://www.farming-simulator.com/mod.php?mod_id=316057) | Roadside mowing contracts; dependency and multiplayer changelog; no script inspection. |
| S756 | [Hymach Energy ModHub](https://www.farming-simulator.com/mod.php?mod_id=306871&title=fs2025) | Hydraulic boom mower/mulcher for verges and slopes; documented tool, not automation API. |
| S757 | [Real Snow ModHub](https://www.farming-simulator.com/mod.php?country=en&lang=en&mod_id=373954&title=fs2025) | Advertised deeper snow and compaction tracks, host settings; actual state and effects untested. |
| S758 | [Snow Melter ModHub](https://www.farming-simulator.com/mod.php?mod_id=347425&title=fs2025) | Game recipe and storage; physical mass/energy mapping unknown. |
| S759 | [Real Mower ModHub](https://www.farming-simulator.com/mod.php?mod_id=303281&title=fs2025) | Mowing outside purchasable land; provider capability does not establish authority. |
| S760 | [Mow Anywhere Pack ModHub](https://www.farming-simulator.com/mod.php?filter=console&mod_id=315754&title=fs2025) | Mowing and collecting on unowned/non-farmland; explicit permission and custody probe required. |
| S761 | [Hand Lawn Mower ModHub](https://www.farming-simulator.com/mod.php?mod_id=308954) | Small manual equipment; preserve native manual gameplay. |
| S762 | [John Deere Gator Pack ModHub](https://farming-simulator.com/mod.php?mod_id=325563&title=fs2025) | Lists salter and sweeper; actual surface effects unknown. |
| S763 | [FS25 snow ModHub discovery](https://www.farming-simulator.com/mods.php?filter=search&page=0&searchMod=snow&title=fs2025) | Dynamic listing of plows, pushers and other mods; not an installed census. |
| S764 | [Lizard HLF 20 ModHub](https://www.farming-simulator.com/mod.php?mod_id=359077&title=fs2025) | Emergency Pack support and rescue equipment advertised; installed lifecycle and actual actions unknown. |
| S765 | [GIANTS town projects and collectibles preview](https://www.farming-simulator.com/newsArticle.php?campaignIndex=51&country=es&lang=en&news_id=565) | Town construction and collectible progression; preserve manual discovery and native reward. |
| S766 | [GIANTS Highlands productions and decorations](https://www.farming-simulator.com/newsArticle.php?news_id=645) | Castle restoration, new decorative plants and seasonal decorations; no edit API. |
| S767 | [GIANTS FS25 overview and cooperative play](https://www.farming-simulator.com/newsArticle.php?country=cz&lang=en&news_id=544) | Community building projects and multiplayer cooperation; no installed capability census. |
| S768 | [GIANTS Highlands Fishing release](https://farming-simulator.com/newsArticle.php?news_id=650) | Separate casual and professional fishing, construction and exploration; no automation interface. |
| S769 | [Winter road maintenance survey part I](https://doi.org/10.1016/j.cor.2004.07.006) | Abstract: strategic, tactical and operational design including service levels and depots. |
| S770 | [Winter road maintenance survey part IV](https://www.sciencedirect.com/science/article/pii/S0305054805001565) | Abstract: route and fleet sizing for plowing and snow disposal. |
| S771 | [Winter road maintenance survey part II](https://www.sciencedirect.com/science/article/pii/S0305054804001637) | Abstract: snow disposal sites, sector allocation and urban haulage. |
| S772 | [Xie et al. deicing salt spreading routing (2013)](https://doi.org/10.1016/j.sbspro.2013.08.108) | Abstract: capacity and route balance with genetic algorithm; no transfer of reported performance. |
| S773 | [Raghestani and Keßler route optimisation (2019)](https://vbn.aau.dk/en/publications/route-optimisation-for-winter-maintenance/) | Abstract: Danish capacitated arc routing with randomized construction and annealing. |
| S774 | [Kinable et al. snow plow routing (2021)](https://doi.org/10.1080/24725854.2020.1831713) | Abstract: constraint programming, graph transformation and actual Pittsburgh case; full comparison not reproduced. |
| S775 | [Nguyen and Tran GIS snowplow optimization (2024)](https://doi.org/10.1016/j.tra.2023.103911) | Abstract/summary: GIS and constraint optimization; full evaluation pending. |
| S776 | [Nguyen and Tran snow/ice route removal (2024)](https://doi.org/10.1061/JCRGEI.CRENG-721) | Abstract: constraint model and fleet sizing under service constraints. |
| S777 | [Xu et al. real-world plow routes and depots (2022)](https://doi.org/10.1177/03611981221077264) | Abstract: Ontario multi-municipality GIS, depots and deadhead baseline. |
| S778 | [Salting route optimization in Hungary](https://www.sciencedirect.com/science/article/pii/S2352146516302915) | Abstract: depot decentralization and capacity; case-specific economics. |
| S779 | [DIMACS CARP/NEARP challenge](https://dimacs.rutgers.edu/programs/implementation-challenges/vehicle-routing/implementation-challenge-vehicle-routing/capacitated-arc-routing) | Benchmark families including Lancashire winter gritting; files not acquired, terms/checksums pending. |
| S780 | [Yi Mei CARP dataset catalogue](https://meiyi1986.github.io/resources/) | Benchmark family discovery; no downloaded dataset or validation. |
| S781 | [FHWA RWIS technology brief](https://ops.fhwa.dot.gov/weather/resources/publications/tech_briefs/rwis.htm) | Pavement temperature and chemical/precipitation observations; no treatment policy adopted. |
| S782 | [Finnish Meteorological Institute road weather model](https://en.ilmatieteenlaitos.fi/road-weather-model) | One-dimensional energy-balance road condition model; no code or validation data acquired. |
| S783 | [EPA deicing material application and storage BMP](https://www.epa.gov/system/files/documents/2021-11/bmp-deicing-material-application-and-storage.pdf) | Search-index excerpt: environmental impact of soluble salts; no full PDF appraisal or real application advice. |
| S784 | [FHWA roadside revegetation chapter 3](https://environment.fhwa.dot.gov/env_topics/ecosystems/roadside_revegetation/ch03.aspx) | Vegetation management and pollinator impacts of mowing timing. |
| S785 | [FHWA pollinators and roadside management practices](https://environment.fhwa.dot.gov/env_topics/ecosystems/Pollinators_Roadsides/BMPs_pollinators_roadsides.aspx) | Habitat inventory and region-specific mowing objectives; not universal policy. |
| S786 | [FHWA roadside landscape BMPs](https://environment.fhwa.dot.gov/env_topics/ecosystems/Pollinators_Roadsides/BMPs_pollinators_landscapes.aspx) | Clear zone vs operational and buffer zone; preserve distinct objectives. |
| S787 | [EPA green infrastructure operation and maintenance](https://www.epa.gov/green-infrastructure/green-infrastructure-installation-operation-and-maintenance) | Routine inspection, vegetation, sediment and structural maintenance; local responsibilities vary. |
| S788 | [On the Durability of Icephobic Coatings review (2024)](https://doi.org/10.3390/ma17010235) | Bioinspired surface structures and coating durability; no universal superiority. |
| S789 | [Surface design strategies for mitigating ice and snow accretion (2022)](https://doi.org/10.1016/j.matt.2022.04.012) | Review abstract: distinct ice shedding, anti-icing and snow repellency, durability limitations. |


## Phase XXI — human factors, accessibility and cooperative control

| ID | Source | What it establishes / limitation |
|---|---|---|
| S790 | [Interactive Control v1.2.0.1](https://farming-simulator.com/mod.php?mod_id=323135&title=fs2025) | ModHub describes cab/outside switches, animations, engine and implement functions; earlier multiplayer join synchronization fix. No source audit or universal vehicle support. |
| S791 | [Headtracking MouseControl for IC](https://www.farming-simulator.com/mod.php?mod_id=357308&title=fs2025) | Mode-specific remappable cursor toggle/hold for headtracking users, requires IC and active device. |
| S792 | [Mouse Steering v1.4.0.0](https://www.farming-simulator.com/mod.php?mod_id=334353) | Listing describes mouse steering, differential steering and multiplayer/re-entry sync improvements. Actual source/license and compatibility pending. |
| S793 | [Mouse Click Actions v1.0.1.0](https://www.farming-simulator.com/mod.php?mod_id=366477) | When IC is present, delegates interaction and provides labels; standalone has persistent interactions per author. Explicit redistribution restriction; no code used. |
| S794 | [Precision Track](https://www.farming-simulator.com/mod.php?mod_id=374157&title=fs2025) | Describes straight parallel guidance from chosen heading plus gear and differential modes; no field-boundary dependency claimed. |
| S795 | [GPS Locks The Steering Wheel](https://www.farming-simulator.com/mod.php?mod_id=314942) | Virtual wheel animation behavior during guidance; NOT evidence of actual force-feedback hardware or authority. |
| S796 | [Passenger Seat in Singleplayer](https://www.farming-simulator.com/mod.php?country=cl&lang=en&mod_id=371121) | Author describes enabling native passenger-seat system in singleplayer; vehicle preparation required; no runtime validation. |
| S797 | [Continue Driving After Exit](https://www.farming-simulator.com/mod.php?country=at&lang=de&mod_id=368798) | Author describes continued cruise when exiting under particular conditions; occupancy is not motion or authority. Never infer stopped from empty cab. |
| S798 | [SDL3 RumbleJoystick](https://wiki.libsdl.org/SDL3/SDL_RumbleJoystick) | Optional finite rumble effects, each call replaces previous effect; zero intensity cancels. No game-side adapter or hardware compatibility established. |
| S799 | [GIANTS ControlBarDisplay v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=20&version=script) | Control definitions associate action, availability and touch-trigger conditions; candidate action-context evidence, no universal binding support. |
| S800 | [Shared versus traded control in driving (2023)](https://doi.org/10.1080/00140139.2022.2153175) | Review distinguishes shared physical/haptic versus decoupled input and traded control, including per-input arrangements. |
| S801 | [Báez et al., Haptic Shared Planning and Control (2026)](https://doi.org/10.1177/00187208261483656) | Abstract: steering conflicts and haptic intent negotiation; no agricultural/game replication or full paper review. |
| S802 | [Xbox Accessibility Guideline 107 Input](https://learn.microsoft.com/en-us/xbox/accessibility/xbox-accessibility-guidelines/107) | Game-specific input flexibility and accessible alternatives; feasibility requires platform tests, no conformance claim. |
| S803 | [Xbox Accessibility Guidelines catalogue](https://learn.microsoft.com/en-us/xbox/accessibility/guidelines) | Input, cues, navigation, focus, errors, motion, communications and documentation; candidate test scope, not a certificate. |
| S804 | [Game Accessibility Guidelines: remapping](https://gameaccessibilityguidelines.com/allow-controls-to-be-remapped-reconfigured/) | Game-level remapping important independent of system-level remapping; general guidance. |
| S805 | [SDL3 GetJoystickAxis](https://wiki.libsdl.org/SDL3/SDL_GetJoystickAxis) | Axis index meaning unspecified, signed samples, jitter tolerance; zero also possible on error. No direct FS25 integration established. |
| S806 | [SDL3 GetJoystickProperties](https://wiki.libsdl.org/SDL3/SDL_GetJoystickProperties) | Explicit read-only capability properties for LED and rumble; optional adapter discovery, not guaranteed force feedback. |
| S807 | [SDL3 HapticEffect](https://wiki.libsdl.org/SDL3/SDL_HapticEffect) | Typed effects and durations including indefinite effects; proposed FAE policy prohibits unbounded effects. Native hardware adapter not verified. |
| S808 | [SDL3 StopHapticEffects](https://wiki.libsdl.org/SDL3/SDL_StopHapticEffects) | Stop call may fail; local watchdog/finite duration and independent verification required if supported. |
| S809 | [Linux kernel force-feedback documentation](https://docs.kernel.org/6.15/input/ff.html) | Device-dependent EV_FF features, spring/damping/constant/periodic effects and gain; no supported device or game path inferred. |
| S810 | [Kleppmann, How to do distributed locking (2016)](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) | Resource-side fencing prevents delayed old-lease writes only if checked at the actual resource. Conceptual reference, no external lock service requirement. |

## Phase XXII — implement manipulation and quality

S811–S834 are new entries, not independent validations. Reuse existing native and research entries; no copied proprietary code or full-text standard claims.

| ID | Source | Evidence and limitations |
|---|---|---|
| S811 | [Attach Implements Manually v1.0.1.0](https://www.farming-simulator.com/mod.php?mod_id=340665&title=fs2025) | Separate service connections, configurable couplers, brakes/chocks, MP save fixes; ModHub description only. |
| S812 | [Manual Attach v1.1.0.0](https://farming-simulator.com/mod.php?mod_id=340627&title=fs2025) | Distinct hitch/PTO/hose prerequisites and special cases; synchronization fixes; installed code/license not reviewed. |
| S813 | [Manual Hydraulic Control](https://www.farming-simulator.com/mod.php?mod_id=367607&title=fs2025&country=en&lang=en) | Stepless lift, ground contact work-state, load/RPM-dependent movement advertised; not actual hydraulic model evidence. |
| S814 | [Manual Machine Hydraulics Control](https://www.farming-simulator.com/mod.php?mod_id=374138&country=dk&lang=en) | v1.0.0.1 listing, separate linkage and folding settings, engine requirement; conflicts untested. |
| S815 | [GIANTS BaleGrab v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=634&version=script) | Configured mounting thresholds, movement override and mount/unmount; not force measurements. |
| S816 | [GIANTS PowerTakeOffs v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=779&version=script) | Native PTO specialization; candidate service-state integration, no universal hydraulic/physical validation. |
| S817 | [GIANTS HookLiftTrailer v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=684&version=engine) | Post-attach hooklift identification, recorded attachment object/joint and lock state; probe actual sequence. |
| S818 | [Damped least squares comparison (2017)](https://doi.org/10.1016/j.ifacol.2017.08.1209) | Review tests singularities, velocity limits and unreachable targets; limitations remain; abstract screen. |
| S819 | [Multi-waypoint IK in harvesting (2026)](https://doi.org/10.1016/j.measurement.2025.120002) | Constrained multi-waypoint IK for redundant tomato manipulator; abstract, no universal feasibility. |
| S820 | [OMPL state validity checking](https://ompl.kavrakilab.org/core/stateValidation.html) | Separate state and motion validators; collision geometry supplied by consumer. |
| S821 | [MoveIt OMPL planner documentation](https://moveit.picknik.ai/main/doc/examples/ompl_interface/ompl_interface_tutorial.html) | Discretization affects collision checking; document warns default checks are not continuous; no dependency choice. |
| S822 | [Richardson-Little and Damaren, excavation compliance (2008)](https://doi.org/10.1061/(ASCE)0893-1321(2008)21:1(27)) | Contact-aware position accommodation and soil-bucket interaction; abstract only. |
| S823 | [Zou et al., dynamic digging trajectory (2018)](https://doi.org/10.1177/1464419318812589) | Task-space dynamic digging with soil/bucket interaction; abstract only. |
| S824 | [ISO 4413:2010](https://www.iso.org/standard/44781.html) | Hydraulic fluid power rules and safety scope, catalogue only. |
| S825 | [ISO 7241:2023](https://www.iso.org/standard/82510.html) | Quick-action coupling interfaces and basic performance; series A/B distinctions; catalogue only. |
| S826 | [ISO 11471:2025](https://www.iso.org/standard/90394.html) | Remote hydraulic service and control coding; catalogue only. |
| S827 | [ISO 5675:2021](https://www.iso.org/standard/76702.html) | Agricultural quick-action hydraulic couplers, excludes braking lines; catalogue only. |
| S828 | [ISO 7256-1:1984](https://www.iso.org/standard/13910.html) | Precision drill test scope includes depth measurement; catalogue only. |
| S829 | [UMN Extension corn planting](https://extension.umn.edu/agriculture/crop-production/corn/strategies-successful-corn-planting) | Seed-to-soil contact, depth uniformity and speed effects; crop/region-specific context. |
| S830 | [ILVO spray boom distribution](https://spraytechlab.ilvo.vlaanderen.be/en/accredited-tests/spray-boom-distribution) | Standardized ISO 5682-2 lab measurement of distribution and coefficient of variation. |
| S831 | [Sprayer boom movements and longitudinal distribution (2003)](https://doi.org/10.1016/S0261-2194(03)00045-0) | Field and laboratory boom-motion/distribution experiment; abstract, no transfer of specific CV values. |
| S832 | [Chen et al., Fin Ray gripper with feedback (2022)](https://doi.org/10.3390/agriculture12111802) | 25 apples per picking condition; rigid 100% picking/16% skin damage, soft+slip 80%/0%, soft without slip 96%/8%; small study, no zero-risk inference. |
| S833 | [Wang et al., soft robotic apple gripper (2023)](https://doi.org/10.1016/j.compag.2022.107552) | Soft fingers and suction, orchard detachment 75.6%, harvesting 70.77%, damage 4.55%; abstract, denominators not pooled. |
| S834 | [Li et al., underactuated rigid-flexible apple end effector (2026)](https://doi.org/10.3390/agriculture16020178) | Experiments across fruit sizes and force/grasp time; no identical cross-paper conditions or full field validation. |


## Phase XXIII — simulation clocks and reproducibility

| ID | Source | Evidence and limits |
|---|---|---|
| S835 | [Dedicated Servers – FS25 (community guide)](https://www.farmsimgame.com/Docs/Farming-Simulator-25/Dedicated-Servers/) | Pause if empty, separate save and web API intervals; community documentation, actual server behavior untested. |
| S836 | [GIANTS AnimatedObject scripting reference](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=63&class=568&version=script) | hourChanged checks server role and opening-hours state; no guarantee of catch-up. |
| S837 | [Real Time Sync ModHub](https://www.farming-simulator.com/mod.php?mod_id=306897) | UTC sync, fast-forward or slow-down/time set, sleep disabled; listing only. |
| S838 | [FastNight ModHub](https://www.farming-simulator.com/mod.php?mod_id=306236) | Scheduled time-scale changes, MP admin management; listing only. |
| S839 | [Ingame Time Operating Hours ModHub](https://www.farming-simulator.com/mod.php?mod_id=311491&title=fs2025) | Explicit scale of fuel and hours with in-game time; provider-specific listing, no measured equivalence. |
| S840 | [BetterSleep ModHub (2026-11-25)](https://farming-simulator.com/mod.php?country=ca&lang=en&mod_id=377519) | Per-farm sleep limits and multi-day time off; new listing, source and behavior unverified. |
| S841 | [SimPy time and scheduling](https://simpy.readthedocs.io/en/stable/topical_guides/time_and_scheduling.html) | Sequential event handling and insertion ID for ties; independent comparison candidate. |
| S842 | [FMI 3.0.2 specification](https://fmi-standard.org/docs/3.0.2/) | Clocks, co-simulation early return, event mode and capabilities; master algorithm not supplied. |
| S843 | [APSIM Clock model documentation](https://docs.apsim.info/model/Clock) | Daily time steps and ordered day/month/year events; model licensing separately gated. |
| S844 | [Chrono 9.0.0 terrain models](https://api.projectchrono.org/9.0.0/vehicle_terrain.html) | Deformable soil and empirical SCM parameters; candidate reference not runtime dependency. |
| S845 | [ROS 2 Clock and Time design](https://design.ros2.org/articles/clock_and_time.html) | Separate time abstractions and backward jumps; simulation clock not hardware lease time. |
| S846 | [NASA-STD-7009B catalogue](https://standards.nasa.gov/standard/NASA/NASA-STD-7009) | Model lifecycle and credibility scope, verification and validation; catalogue only. |
| S847 | [NASA-HDBK-7009B catalogue (2026)](https://standards.nasa.gov/standard/nasa/nasa-hdbk-7009) | Implementation guidance for modeling/simulation; catalogue only. |
| S848 | [W3C PROV overview](https://www.w3.org/TR/prov-overview/) | Provenance concepts and interchange; no mandated RDF runtime. |
| S849 | [ACM SIGSIM artifact evaluation guidelines](https://sigsim.acm.org/conf/pads/2024/blog/artifact-evaluation/) | Runnable artifact, environment, instructions, dependencies, figures; no peer evaluation performed. |
| S850 | [SPEC CPU2026 run and reporting rules](https://spec.org/cpu2026/docs/runrules.html) | Repeated validated runs, disclosed system and conditions; not a SPEC result. |
| S851 | [Random123 counter-based RNG](https://random123.com/) | Stateless indexed draws and parallel streams; license and implementation qualification pending. |
| S852 | [Modeling Using Discrete Event Simulation (2012)](https://journals.sagepub.com/doi/10.1177/0272989x12455462) | Separate common random streams and variance-reduction guidance; domain transfer unvalidated. |


## Phase XXIV — interoperability and operational trust

| ID | Source | Evidence and limits |
|---|---|---|
| S853 | [AEF Agricultural Interoperability Network (AgIN)](https://www.aef-online.org/aef-ag-in/) | Membership, agreement, conformance, financial contribution; optional future adapter only. |
| S854 | [OPC UA Companion Specifications overview](https://opcfoundation.org/about/opc-technologies/opc-ua/ua-companion-specifications/) | Industry information models, profiles, transport and semantic scopes. |
| S855 | [OPC UA online reference](https://reference.opcfoundation.org/) | Machinery jobs, process, result transfer, energy management, robotics and cranes model catalogue; no equipment validation. |
| S856 | [RFC 8785 JSON Canonicalization Scheme](https://datatracker.ietf.org/doc/html/rfc8785) | Informational RFC; strict encoding requirements and interoperability caveats; no canonicalization implementation. |
| S857 | [RFC 8949 CBOR](https://datatracker.ietf.org/doc/html/rfc8949) | Deterministic encoding restrictions; candidate not mandatory wire format. |
| S858 | [GIANTS PlayerSetFarmEvent v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=95&version=script) | Stream and connection role example; no proof of complete authorization. |
| S859 | [GIANTS HusbandryFenceCustomizeStartEvent v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=65&version=script) | Connection-derived user lookup in event; actual provider path untested. |
| S860 | [GIANTS ProductionPointProductionStateEvent](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=30&class=334&version=engine) | Production state stream and dispatch; authorized runtime verification needed. |
| S861 | [OWASP File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html) | Parser and archive threat boundaries, size and isolation controls. |
| S862 | [OWASP XML External Entity Prevention](https://cheatsheetseries.owasp.org/cheatsheets/XML_External_Entity_Prevention_Cheat_Sheet.html) | Parser-specific external resolution controls, fail closed if unsupported. |
| S863 | [NIST SP 800-82 Rev.4 initial public draft](https://csrc.nist.gov/pubs/sp/800/82/r4/ipd) | 2026-09-21 draft, comments due 2026-11-30; not final, r3 remains final. |
| S864 | [NIST SP 800-207 Zero Trust Architecture](https://csrc.nist.gov/pubs/sp/800/207/final) | Resource and identity focus, no implicit trust by location; no mandatory cloud. |
| S865 | [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) | Deny by default and validate each request; local authorization required. |
| S866 | [OWASP Authorization Patterns](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Patterns_Cheat_Sheet.html) | Policy decision vs enforcement point; protect actual resource. |
| S867 | [OWASP LLM Prompt Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) | Independent action validation, least privilege and untrusted model output. |
| S868 | [EUR-Lex Data Act summary](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=LEGISSUM%3A4723374) | General applicability from 2025-09-12; supplements S366, not independent law. |


## Phase XXV — dependency lifecycle and reuse qualification

| ID | Source | Evidence and limits |
|---|---|---|
| S869 | [Cargo dependency resolution](https://doc.rust-lang.org/cargo/reference/resolver.html) | Lockfile and resolver, feature and version unification; does not prove selected feature closure. |
| S870 | [Cargo features](https://doc.rust-lang.org/cargo/reference/features.html) | Default features and additive feature unification; inspect effective features. |
| S871 | [Cargo tree](https://doc.rust-lang.org/cargo/commands/cargo-tree.html) | Duplicate versions, edge/feature filters, locked/offline; not equivalent to source-clone detection. |
| S872 | [Cargo metadata](https://doc.rust-lang.org/cargo/commands/cargo-metadata.html) | Structured dependency metadata with locked resolution; use actual selected target/build context. |
| S873 | [Cargo vendor](https://doc.rust-lang.org/cargo/commands/cargo-vendor.html) | Vendor registry and Git dependencies for reviewed offline builds; preserve notices. |
| S874 | [Go modules reference](https://go.dev/ref/mod) | Module identity, MVS, replacement/exclusion and go mod graph; declared version not necessarily selected build version. |
| S875 | [Go.mod reference](https://go.dev/doc/modules/gomod-ref) | Module path, minimum toolchain, requirements, replacement and pruning. |
| S876 | [SLSA v1.2 Build provenance](https://slsa.dev/spec/v1.2/build-provenance) | Build inputs, builder trust, resolved dependencies and output subject; verify provenance independently. |
| S877 | [Reproducible Builds definition](https://reproducible-builds.org/docs/definition/) | Same defined source/environment/instructions reproduce specified output bytes; not mere signed release. |
| S878 | [OSV-Scanner supported artifacts and manifests](https://google.github.io/osv-scanner/supported-languages-and-lockfiles/) | Prefer resolved lockfiles; source or manifest scans can differ from installed artifact graph. |
| S879 | [SPDX 3.0.1 Licensing profile](https://spdx.github.io/spdx-spec/v3.0.1/model/Licensing/Licensing/) | Declared and concluded licenses are distinct; reason for mismatch; no automated legal conclusion. |
| S880 | [EUPL 1.2 text](https://eupl.eu/1.2/en/) | Article 5 compatible license appendix and conditions; direction and distribution-specific legal review required. |
| S881 | [SourcererCC, ICSE 2016 preprint](https://arxiv.org/abs/1512.06448) | Token-level near-miss detection with inverted-index filtering; similarity is not semantic equivalence; no fleet scan executed. |

Previously registered entries reused: S325.


## Phase XXVI — community SDK and release strategy

| ID | Source | Evidence and limits |
|---|---|---|
| S882 | [GIANTS Mods & Testing (2025-04-02)](https://www.farming-simulator.com/newsArticle.php?country=ca&lang=en&news_id=608) | Official self-test/QA, combinatorial conflicts and ordinary console script restrictions; not a guarantee of compatibility or FAE approval. |
| S883 | [GDN FS25 mapping and vehicle tutorials](https://gdn.giants-software.com/videoTutorials2.php?LANGUAGE=en) | Existing authoring pipeline, functional nodes, XML, physics, fields, streets and splines; use official tools, no runtime validation. |
| S884 | [GIANTS SpecializationUtil v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=77&class=614&version=engine) | Registration, events, listeners, overwritten functions; not enforceable security isolation. |
| S885 | [Semantic Versioning 2.0.0](https://semver.org/) | Public API and immutable versioned releases; 0.x instability, not evidence of binary or semantic compatibility. |
| S886 | [JSON Schema object reference](https://json-schema.org/understanding-json-schema/reference/object?highlight=unevaluated) | Closed objects and composed schemas; explicit versioned compatibility, not parser security. |
| S887 | [NIST ACTS project](https://csrc.nist.gov/Projects/Automated-Combinatorial-Testing-for-Software) | Established constrained interaction testing and coverage algorithms; tool not executed. |
| S888 | [NIST measuring combinatorial coverage (2015)](https://www.nist.gov/publications/measuring-and-specifying-combinatorial-coverage-test-input-configurations) | Coverage measurement methodology; static input interaction coverage not runtime correctness. |
| S889 | [NIST software failure interactions](https://csrc.nist.gov/projects/automated-combinatorial-testing-for-software/combinatorial-methods-in-testing/interactions-involved-in-software-failures) | t-way coverage and empirical evidence; no guarantee of finding all defects. |
| S890 | [TUF security properties](https://theupdateframework.io/docs/security/) | Rollback, freeze, compromised metadata and other update threats; no implementation selected. |
| S891 | [TUF overview](https://theupdateframework.io/docs/overview/) | Download and metadata verification scope, distinct from safe install and migration. |
| S892 | [Open Source Guides: welcoming communities](https://opensource.guide/building-community/) | Contributor onboarding/funnel; community structure not tested. |
| S893 | [GitHub issue forms syntax](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms) | Structured report intake (preview); not automatic evidence validation. |
| S894 | [GitHub private vulnerability reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately) | Private security intake only when enabled; no repository configured or modified. |

Previously registered entries reused: S92, S96, S470.


## Phase XXVII — playable property twins and calibration

| ID | Source | Evidence and limits |
|---|---|---|
| S895 | [OGC CityGML 3.0](https://www.ogc.org/standards/citygml/) | Semantic 3D city model and encoding; not survey or building-physics validation. |
| S896 | [OGC LandInfra / InfraGML](https://www.ogc.org/standards/infragml/) | Land, facilities, survey, road, railway and alignment concepts; candidate interchange, not full normative review. |
| S897 | [PROJ coordinate operation computation](https://proj.org/en/stable/operations/operations_computation.html) | Area of use, accuracy and grid availability affect coordinate operation selection; pin actual operation and grid. |
| S898 | [PROJ glossary: ballpark transformation](https://proj.org/en/stable/glossary.html) | Unknown-accuracy approximate datum transformations; round-trip is not geodetic validation. |
| S899 | [Copernicus ERA5-Land hourly data](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land) | Historical reanalysis at 9 km native resolution, hourly, not farm observation or future weather prediction. |
| S900 | [Joint LAI and soil moisture assimilation in WOFOST (2019)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6679303/) | Sentinel-based LAI/soil moisture assimilation, winter wheat in Hengshui, 2016–2017; crop/site-specific field comparison, not general transfer. |
| S901 | [Gneiting et al., probabilistic forecasts, calibration and sharpness (2007)](https://doi.org/10.1111/j.1467-9868.2007.00587.x) | Calibration and sharpness jointly evaluate predictive distributions; no particular model admitted. |
| S902 | [Gneiting and Raftery, strictly proper scoring rules (2007)](https://doi.org/10.1198/016214506000001437) | CRPS, interval and other proper scoring rules; empirical finite distribution reference, not field validity. |
| S903 | [Forecasting: Principles and Practice, time-series cross-validation](https://otexts.com/fpp3/tscv.html) | Rolling forecast origins, no future data in training, horizon-specific validation; spatial and group holdout additional. |
| S904 | [Glasserman and Yao, common random numbers (1992)](https://business.columbia.edu/faculty/research/some-guidelines-and-guarantees-common-random-numbers) | Common exogenous draws for stochastic system comparison; variance benefit conditional on dependence structure. |

Previously registered entries reused: S31, S57, S173, S176, S185, S235, S464, S465, S608, S609, S610, S846, S847.


## Phase XXVIII — deep biomimetics and scientific transfer

| ID | Source | Evidence and limits |
|---|---|---|
| S905 | [AntBot: six-legged robot homing (2019)](https://pubmed.ncbi.nlm.nih.gov/33137736/) | Prototype with 14 optical pixels; mean homing error as small as 0.67% under suitable lighting. Not tractor accuracy or a complete collision sensor. |
| S906 | [Passive water ascent in a tall scalable synthetic tree (2020)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6959229/) | 19 millimetric conduits and nanoporous evaporative element, ascent above 3 m; evaporation/flow regimes. Not free energy or proof of irrigation throughput. |
| S907 | [Underground water extraction using synthetic trees (2026)](https://pmc.ncbi.nlm.nih.gov/articles/PMC13523758/) | Water-saturated soil, evaporative leaf and condensing still with controlled heat; hydraulic model; not dry-land extraction yield. |
| S908 | [Multistage gradient bioinspired riblets (2023)](https://pmc.ncbi.nlm.nih.gov/articles/PMC9996761/) | Flexible riblets: maximum 16.8% drag reduction at 0.5 m/s and 69.6% reduced Chlorella adhesion area in reported tests; no general component or lifetime savings. |
| S909 | [Experimental studies of bioinspired shark denticles (2024)](https://doi.org/10.1093/icb/icae086) | Geometry and boundary-layer interaction vary across denticles; compare operating regimes and substrate; no automatic transfer. |
| S910 | [Lotus self-cleaning revisited (2026)](https://doi.org/10.1007/s00425-026-04937-9) | Perspective by original investigator on roughness, adhesion, water repellency and unresolved removal physics. Superhydrophobicity alone not cleaning performance. |
| S911 | [Biomimetic vibrissal sensing for robots (2011)](https://pubmed.ncbi.nlm.nih.gov/21969690/) | Shrewbot demonstrates active whisker contact sensing and low-latency movement adaptation; not safe stand-alone vehicle sensing. |
| S912 | [Biomimetic multimodal whisker sensor (2026 pre-proof)](https://doi.org/10.1016/j.sna.2026.118463) | Strain-based contact localization and airflow estimates; mobile robot demonstrations. Pre-proof, not independently replicated. |
| S913 | [Bone-inspired microarchitectures achieve enhanced fatigue life (2019)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6900498/) | Transverse struts in bone-derived printed models increased fatigue life 10–100x; 5–9x in synthetic microlattices. Specimen geometry/material/loading-specific; not full-scale machine lifetime. |
| S914 | [Briat et al. antithetic integral feedback (2016)](https://doi.org/10.1016/j.cels.2016.01.004) | Mathematical biomolecular homeostasis motif under stated conditions; conventional feedback remains engineering comparator. |
| S915 | [Aoki et al. biomolecular integral controller (2019)](https://www.nature.com/articles/s41586-019-1321-1) | Engineered growth-rate control and adaptation in E. coli; no direct transfer to machinery or field safety. |
| S916 | [Ohkubo et al. shoot-to-root mobile polypeptides (2017)](https://www.nature.com/articles/nplants201729) | Nitrogen-deficit signal up, descending CEPD and local nitrate gate in Arabidopsis; mapped to existing 20 Watts C-207/Candidate 013; no new optimizer claim. |
| S917 | [Bacteria-based concrete repair field pilot (2015)](https://www.sciencedirect.com/science/article/pii/S2214509514000333) | Parking garage repair: reduced leakage and better freeze/thaw resistance in treated specimens; pilot, long-term performance unresolved; no strength restoration or safety claim. |
| S918 | [Microbial self-healing in aged concrete (2026)](https://doi.org/10.1016/j.conbuildmat.2026.145408) | One-year cured concrete: reported 93% area closure for 300 micrometre crack after 28 days; closure does not establish restored structural capacity or service-life extension. |
| S919 | [Miklosovic et al. leading-edge tubercles (2004)](https://doi.org/10.1063/1.1688341) | Wind tunnel scale-model flipper stall-angle delay about 40%; not general fan, turbine or vessel efficiency. |
| S920 | [20 Watts fungal resource allocation audit](https://github.com/tekmora/20-watts-was-enough/blob/main/research/audits/2026-08-05-fungal-networks-resource-allocation.md) | Existing project audit retains Candidate 001 and 013, containment stress under 005; no new principle. Blob receipt recorded, branch mutable. |
| S921 | [20 Watts Candidate 013 deficit-capability routing](https://github.com/tekmora/20-watts-was-enough/blob/main/experiments/candidates/013-deficit-capability-routing.md) | Held composition; local joint capability gate, resource/communication budgets, centralized/backpressure/primal-dual comparators. Not accepted claim. |
| S922 | [Rhizomorph fungal mapping](https://github.com/lusoris/rhizomorph/blob/main/docs/fungal-mapping.md) | All five mappings are analogies; three planned, two not designed; no measured gain. Existing ownership boundary. |

Previously registered sources: S700–S722 and the later phase additions referenced in the mechanism register.


## Phase XXIX — remaining gameplay and player choice

| ID | Source | Evidence and limits |
|---|---|---|
| S923 | [Hand Tools pack](https://www.farming-simulator.com/mod.php?country=en&lang=en&mod_id=369801&title=fs2025) | ModHub describes manual fork/shovel material transfer, animal feeding, scythe and rake; configured capacities are game quantities, not human ergonomic limits. |
| S924 | [Hand Plant Saplings](https://www.farming-simulator.com/mod.php?country=gb&lang=en&mod_id=336952) | ModHub describes backpack and storage capacity, hand shovel, suitable ground and tool return on player exit; free-mode permission is provider-specific. |
| S925 | [Horse Care Manager](https://www.farming-simulator.com/mod.php?country=gb&lang=en&mod_id=306867) | Listing offers delegated horse training and a scheduled execution hour; does not establish physical riding or exact state writes. |
| S926 | [Post Service](https://www.farming-simulator.com/mod.php?mod_id=321355&title=fs2025) | Roleplay delivery packages represented as 100 L game quantity; author warns of package loss on update. No proof of actual parcel semantics or migration. |
| S927 | [Farming RP Pack](https://www.farming-simulator.com/mod.php?mod_id=341183) | Listing advertises restrictions on fast travel, loans, rented contract vehicles, auto distribution, animal delivery and manual lifting; reconcile each installed restriction, do not bypass it. |
| S928 | [Hide Player Positions](https://www.farming-simulator.com/mod.php?country=en&lang=en&mod_id=371122&title=fs2025) | Listing advertises admin-configured all/own farm/own position visibility and persistence; external overlays need independent scope enforcement. |
| S929 | [Player Workers](https://www.farming-simulator.com/mod.php?mod_id=362019&title=fs2025) | Listing describes matching worker visual style to local player for native/AD/CP workers without changing wages, routes or vehicle behavior; appearance is not control identity. |
| S930 | [Farmer Working Assistant](https://www.farming-simulator.com/mod.php?mod_id=357017&title=fs2025) | Listing describes NPC spawn, field work, travel, shop capacity and removal; do not attribute inventory or authority to ambient agents without verification. |
| S931 | [Forest Challenge](https://www.farming-simulator.com/mod.php?mod_id=323213) | Challenge map description includes land/tools, forest clearing, starting conditions and new-save requirement on update; preserve scenario constraints and progression. |
| S932 | [Store Deliveries](https://www.farming-simulator.com/mod.php?mod_id=307472&title=fs2025) | Listing describes configurable purchase delivery point and fee, not a demonstrated physical logistics job. Only selected explicit abstraction provider. |
| S933 | [Sleep At Will](https://farming-simulator.com/mod.php?mod_id=302533&title=fs2025) | Listing permits on-foot sleep anywhere; check shared clock authorization and existing G36 policy, never automatic time skip. |
| S934 | [Shovel](https://www.farming-simulator.com/mod.php?mod_id=305299) | Hand-held bulk transport, configuration and optional attachment support. Capacities are gameplay parameters; no real-world equivalence. |
| S935 | [Hand tools miscellaneous category](https://www.farming-simulator.com/mods.php?filter=handtoolsMisc&page=0) | Category snapshot includes small tools, cleaning, temporary traffic control and ramps. Listing existence not proof of each effect or complete catalogue. |
| S936 | [GIANTS Player v1.20.0.0](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=69&class=597&version=engine) | Documented carried vs held hand tools and position/yaw access; not permission to control avatars or expose position. |
| S937 | [GIANTS LivestockTrailer v1.20.0.0](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=692&version=engine) | Documented subtype support, cluster state and rideables entering loading trigger; no proof of generic animal automation or safe real transfer. |
| S938 | [Ryan, Rigby and Przybylski (2006), motivational pull of video games](https://doi.org/10.1007/s11031-006-9051-8) | Published abstract reports associations between autonomy, competence, relatedness and enjoyment across four studies; no direct FAE usability evidence or design guarantee. |

Reused: S84, S273, S288, S424, S471, S765.


## Phase XXX — installed content and capability census

| ID | Source | Evidence and limits |
|---|---|---|
| S939 | [GIANTS StoreManager script v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=75&class=609&version=script) | Registered store items, categories, packs and item lookups; not runtime activation or ownership. |
| S940 | [GIANTS StoreManager engine view v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=75&class=609&version=engine) | Store item XML loading and asynchronous tasks, content ID, mod/DLC context; exact current build and runtime phase untested. |
| S941 | [GIANTS TypeManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=77&class=615&version=script) | Type validation and finalization, specialization prerequisites and registry; dynamic behavior and installed types unknown. |
| S942 | [GIANTS ConfigurationManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=15&class=171&version=script) | Configuration registry names and indices, XML paths and selectors; does not enumerate every valid instance combination. |
| S943 | [GIANTS StoreItemUtil v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=90&class=878&version=script) | Species predicates, selectable configuration options and configuration sets; store metadata not actual machine behavior. |
| S944 | [GIANTS FillTypeManager v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=36&class=409&version=script) | Load order and index assignment, mod-added fill types, finalization; indices not permanent semantic identities. |
| S945 | [GIANTS PlaceableSystem v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=66&class=594&version=script) | Preplaced/deleted unique IDs and save lifecycle; not a complete catalogue or permission proof. |
| S946 | [Official FS25 update listing, checked 2026-11-29](https://www.farming-simulator.com/updates.php/changelogs/changelogs/fs25.php?country=us&lang=en) | Published 1.25.1 installer reference and separate DLC updates, including Pumps n Hoses 1.2.1 Nov 3; not installed versions or entitlements. |
| S947 | [Community extended modDesc example (bitfogav)](https://github.com/bitfogav/FS25_Extended_modDesc/blob/main/modDesc.xml) | Representative descriptor declarations for store items, maps, dependencies, type/specialization and source files; not official schema or proof of runtime behavior. |

Reused: S70, S99, S193, S210.


## Phase XXXI — runtime bridge and execution budgets

| ID | Source | Evidence and limits |
|---|---|---|
| S948 | [GIANTS PlayerSystem v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=69&class=602&version=script) | Server player XML save sequence; no bound or atomic publication guarantee. |
| S949 | [GIANTS community data-export thread (2022)](https://gdn.giants-software.com/thread.php?categoryId=3&threadId=10065) | Historical Lua profile-path and file export advice, not FS25 runtime or certification evidence. |
| S950 | [Rust std::fs::rename](https://doc.rust-lang.org/std/fs/fn.rename.html) | Same-mount requirement and platform differences; no native Lua equivalence. |
| S951 | [Rust std::fs::File](https://doc.rust-lang.org/std/fs/struct.File.html) | sync_all and sync_data semantics; not an engine transaction or tested durability. |
| S952 | [Rust std::sync::mpsc](https://doc.rust-lang.org/std/sync/mpsc/index.html) | Bounded and unbounded standard channels; compare blocking/nonblocking behavior; no dependency admission. |
| S953 | [Tokio bounded mpsc channel](https://docs.rs/tokio/latest/tokio/sync/mpsc/fn.channel.html) | Bounded buffer and backpressure; asynchronous wait is not permission to block native callbacks. |
| S954 | [Linux kernel PSI](https://docs.kernel.org/accounting/psi.html) | CPU, memory and I/O pressure and stall measurements; no game-specific metric. |
| S955 | [Linux perf stat manual](https://man7.org/linux/man-pages/man1/perf-stat.1.html) | Performance counters and elapsed/CPU times; availability and permissions platform-specific. |
| S956 | [Windows Performance Recorder resource profiles](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/recording-for-resource-based-analysis) | CPU, file/disk I/O, heap and power tracing; separate native validation. |
| S957 | [SQLite WAL documentation](https://www3.sqlite.org/wal.html) | Same-host shared-memory constraint; no network-filesystem WAL or game save transaction guarantee. |

Reused: S07, S61, S102, S143, S303.


## Phase XXXII — whole-mod compatibility and effect ownership

| ID | Source | Evidence and limits |
|---|---|---|
| S958 | [Lua 5.1 reference manual](https://www.lua.org/manual/5.1/manual.html) | First-class functions, dynamic table access, metatables and references; general language semantics, not proof of GIANTS runtime version or available APIs. |
| S959 | [Courseplay FS25 FAQ](https://github.com/Courseplay/Courseplay_FS25/wiki/FAQ) | Documents road driving via AutoDrive or native helpers and editor/HUD interaction; historical wiki, no pinned installed behavior. |
| S960 | [FS25 Workflow Manager — Creating Workflows](https://cschoch.github.io/FS25_WorkflowManagerDocs/docs/workflows/creating-workflows) | Documents sequencing AD navigation/unloading and CP fieldwork plus utility and synchronization steps; no actual handover verification. |
| S961 | [Realistic Soil & Fertilizer v2.5.0.0 — author listing](https://www.kingmods.net/en/fs25/mods/74341/realistic-soil-fertilizer) | Author listing explicitly warns against Precision Farming while earlier historical changelog describes compatibility; version-specific claim, no source or runtime inspection. |
| S962 | [GIANTS Storage script v1.20](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=1&class=118&version=script) | Server hourly fill-level-based maintenance charges and storage configuration; observed effect still requires runtime evidence. |
| S963 | [Feature interaction in software product line engineering: a systematic mapping study (2018)](https://doi.org/10.1016/j.infsof.2018.01.016) | Abstract establishes composition/feature interaction as a research problem; not full-text reviewed or specific FS25 testing. |

Reused: S06, S70, S89, S143, S379, S790, S791, S793, S884.


## Phase XXXIII — International scope, edition and engineering requirements

| ID | Source | Evidence and limits |
|---|---|---|
| S964 | [European Commission — machinery harmonised standards](https://single-market-economy.ec.europa.eu/single-market/goods/european-standards/harmonised-standards/machinery-md_en) | Official explanatory index; current Directive and forthcoming Regulation lists must be distinguished; summary does not itself create legal effects. |
| S965 | [EU Machinery Regulation corrigendum](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=celex%3A32023R1230R%2801%29) | Corrects original published dates, including general application on 2027-01-20; read with S27 consolidated version and authentic acts. |
| S966 | [ISO 19014-2:2026](https://www.iso.org/standard/87718.html) | October 2026 edition: hardware and architecture across energy sources; required vs achieved machine performance levels; public abstract only. |
| S967 | [ISO 19014-3:2026](https://www.iso.org/standard/88622.html) | October 2026 edition: environmental testing of electrical/electronic safety-related components; explosion proofing excluded; abstract only. |
| S968 | [ISO 19014-4:2026](https://www.iso.org/standard/87720.html) | October 2026 edition: software and data transmission for safety-related machine control; explicitly excludes cybersecurity; abstract only. |
| S969 | [ISO 19014-5:2026](https://www.iso.org/standard/87719.html) | October 2026 edition: required machine performance level tables; replaces ISO/TS 19014-5:2021; no table values extracted. |
| S970 | [ISO 16231-1:2013](https://www.iso.org/standard/55941.html) | Public scope for stability of self-propelled ride-on agricultural machines; excludes certain small machines, machine-specific rollover standards and road hazards. |
| S971 | [IEC 60204-1:2016+A1:2021](https://webstore.iec.ch/en/publication/71256) | Public catalogue covers machine electrical equipment including coordinated groups; detailed electrical requirements not reviewed. |
| S972 | [ILO Convention C184](https://normlex.ilo.org/dyn/nrmlx_en/f?p=NORMLEXPUB%3A55%3A0%3A%3ANO%3A%3AP55_TYPE%2CP55_LANG%2CP55_DOCUMENT%2CP55_NODE%3ASUP%2Cen%2CC184%2C%2FDocument) | Public treaty articles 6–15 screened: responsibilities, cooperation, training, equipment, material handling, chemicals and installations; national implementation required. |
| S973 | [ILO C184 ratification register](https://normlex.ilo.org/dyn/nrmlx_en/f?p=NORMLEXPUB%3A11300%3A0%3A%3ANO%3A%3AP11300_INSTRUMENT_ID%3A312329) | 23 ratifications shown when checked; Germany ratified 2024-06-12. Ratification and domestic implementation are separate. |
| S974 | [Ontario Regulation 414/05](https://www.ontario.ca/laws/regulation/050414) | Consolidation from 2026-01-01; ss. 1–4 establish farming applicability, self-employed operation without workers exception and listed regulations. Not all Canadian provinces. |
| S975 | [Ontario farming health and safety](https://www.ontario.ca/document/health-and-safety-farming-operations) | Official explanation of employer/worker duties and farm hazards; not a substitute for statute. |
| S976 | [HSE PUWER overview](https://www.hse.gov.uk/work-equipment-machinery/puwer-overview.htm) | Work-equipment use, suitability, inspection, isolation and training; distinct product supply and lifting/pressure regimes. Scope and latest legislation need review. |
| S977 | [UK machinery safety consultation response](https://www.gov.uk/government/calls-for-evidence/machinery-safety-legislation-call-for-evidence/outcome/government-response-to-the-call-for-evidence-on-machinery-safety-legislation) | 2026-02-25 response distinguishes Great Britain and Northern Ireland under Windsor Framework; not final amended law. |
| S978 | [UK 2008 supply regulations annotated schedule 3](https://www.legislation.gov.uk/uksi/2008/1597/schedule/3/paragraph/1) | Live annotations show outstanding effects of S.I. 2026/867; successor text retrieval failed, effective dates unresolved. Tractor risk exclusions differ by scope. |
| S979 | [Safe Work Australia model plant code](https://www.safeworkaustralia.gov.au/doc/model-code-practice-managing-risks-plant-workplace) | Model code last updated 2024-11-14; explicitly requires checking local regulator for legal effect. |
| S980 | [Safe Work Australia plant lifecycle risk guidance](https://www.safeworkaustralia.gov.au/safety-topic/managing-health-and-safety/plant-supply-design-and-registration/managing-risks) | Lifecycle and plant design risk management, including maintenance and disposal. |
| S981 | [WorkSafe NZ — safe use of tractors](https://www.worksafe.govt.nz/topic-and-industry/agriculture/farm-vehicles/tractors/safe-use-of-tractors-fs/) | Good-practice guidance for tractor work, stability, operator training, passengers and distinction from road operation; verify legislation directly. |
| S982 | [South Africa Driven Machinery Regulations notice](https://www.gov.za/documents/notices/occupational-health-and-safety-act-regulations-driven-machinery-24-jun-2015) | Official publication index for 2015 regulations; attachment/full current scope and amendments not reviewed. |
| S983 | [China GB/T 46270-2025 English translation project](https://std.samr.gov.cn/gfs/search/gfsDetailed?id=58C1D878C72B0E0CE06397BE0A0A7444) | Official translation project records 2026-07-31 start and one-year planned cycle; not evidence of final English edition. Original standard S335 remains authoritative lead. |
| S984 | [India BIS electric tractor standard announcement](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2209159&lang=2&reg=3) | 2025-12-28 official announcement describes electric tractor test code IS 19262:2025 including PTO and drawbar testing; not normative test thresholds. |
| S985 | [India BIS electric tractor consultation](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2291862&lang=2&reg=48) | 2026-07-30 stakeholders discussed IS 19262:2025 improvements; does not itself amend the standard. |
| S986 | [MAFF smart agriculture index](https://www.maff.go.jp/j/kanbo/smart/index.html) | Current Japanese index links March 2026 autonomy guidance, agricultural-road procedures, land improvement, API and data contracts. Full linked documents not reviewed. |
| S987 | [Mexico NOM-003-STPS-2023 official gazette](https://www.dof.gob.mx/nota_detalle.php%3Fcodigo%3D5715162%26fecha%3D25/01/2024) | 2024-01-25 publication; farm workplaces, machinery, hazard identification, chemicals, silo work and training; repeal intent for NOM-007-STPS-2000 stated; transition verification remains open. |
| S988 | [Mexico NOM-007-STPS-2000 catalogue](https://platiica.economia.gob.mx/normalizacion/nom-007-stps-2000/) | Catalogue still labels old standard current despite 2024 publication indicating repeal; inconsistent sources require authentic transitional provisions, no inferred current applicability. |
| S989 | [EU AI Act consolidated 27 July 2026](https://eur-lex.europa.eu/eli/reg/2024/1689) | Current consolidated scope includes scientific research distinctions and product-specific treatment; no automatic classification of FAE or release date inference. |
| S990 | [OSHA 29 CFR 1928 index](https://www.osha.gov/laws-regs/regulations/standardnumber/1928/1928TableofContents) | Separate applicability, tractor protective structures, equipment guarding, sanitation and occupational-health provisions; check specific scope and exceptions. |

Reused: S22, S23, S24, S25, S26, S27, S32, S62, S63, S64, S65, S66, S327, S333, S334, S335, S336, S337, S338, S339, S340, S341, S342, S343, S344, S370, S442.


## Phase XXXIV — targeted cross-project qualification follow-up

| ID | Source | What it establishes / limitation |
|---|---|---|
| S991 | [tekmora/Aegis-OS — crates/aegis-tellus/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-tellus/src/lib.rs) | Energy and SCI model; simulated/measured wattage separated; functional-unit fallback and deferral policy specific to Aegis. |
| S992 | [tekmora/Aegis-OS — crates/aegis-tellus-rapl/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-tellus-rapl/src/lib.rs) | RAPL reading-document evaluator; no counter reading or sudo itself; reference profile only. |
| S993 | [tekmora/Aegis-OS — crates/aegis-athena/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-athena/src/lib.rs) | Lifecycle, fixed promotion gate and checkpoint ledger; in-memory model, no update effect. |
| S994 | [tekmora/Aegis-OS — crates/aegis-janus-lifecycle/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-janus-lifecycle/src/lib.rs) | A/B OS lifecycle and rollback model; no signature checking, installation or actual reboot. |
| S995 | [tekmora/Aegis-OS — crates/aegis-vulcan/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-vulcan/src/lib.rs) | DMA validation slice, not DMA transport; recorded target power/latency not measured. |
| S996 | [tekmora/Aegis-OS — crates/aegis-minerva/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-minerva/src/lib.rs) | Bounded expert router, replay and constraint admission; not inference, solver or proof of power/latency. |
| S997 | [tekmora/Aegis-OS — crates/aegis-calliope/src/lib.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-calliope/src/lib.rs) | Media descriptor, plugin slots and quarantine; measured/declared types separate; no thread scheduling or media capture. |
| S998 | [plurano/golusoris — capabilities.yaml](https://github.com/plurano/golusoris/blob/ad7f580171c06bf021ef7d9e47b4d48b18da1582/capabilities.yaml) | Existing package capability inventory with AST, JCS, receipt and bounded Git utility entries; inspect schema before adopting. |
| S999 | [plurano/golusoris — core/crypto/receipt/receipt.go](https://github.com/plurano/golusoris/blob/ad7f580171c06bf021ef7d9e47b4d48b18da1582/core/crypto/receipt/receipt.go) | Ed25519 command receipt Sign/Verify/VerifyOutput; not a physical operation ledger; inspect exact signed payload and trust policy. |
| S1000 | [tekmora/knowledge — tools/knowledge-registry/p1-src03-acquisition-runner/contract.go](https://github.com/tekmora/knowledge/blob/370409751e7cf888ac6ee1834618e387f76803b5/tools/knowledge-registry/p1-src03-acquisition-runner/contract.go) | First source in three-file exact selected top-level block comparison; same 12 blocks. |
| S1001 | [tekmora/knowledge — tools/knowledge-registry/source-acquisition-runner-v3/contract.go](https://github.com/tekmora/knowledge/blob/370409751e7cf888ac6ee1834618e387f76803b5/tools/knowledge-registry/source-acquisition-runner-v3/contract.go) | Second source in exact selected top-level block comparison; same 12 blocks. |
| S1002 | [tekmora/knowledge — tools/knowledge-registry/source-acquisition-plan-enumerator/contract.go](https://github.com/tekmora/knowledge/blob/370409751e7cf888ac6ee1834618e387f76803b5/tools/knowledge-registry/source-acquisition-plan-enumerator/contract.go) | Third source; source explicitly records copied canonicalization machinery; same 12 blocks. |
| S1003 | [tekmora/Aegis-OS — crates/aegis-tellus/src/rapl.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-tellus/src/rapl.rs) | Typed counter range, interval, wrap and energy delta; domain-specific plausibility limit; no hardware validation. |
| S1004 | [tekmora/Aegis-OS — crates/aegis-athena/src/pareto.rs](https://github.com/tekmora/Aegis-OS/blob/d7c34fba59bb4b2191d3e70813a50da3a670173a/crates/aegis-athena/src/pareto.rs) | Fixed four-metric promotion gate (latency, memory, carbon, retention), not arbitrary Pareto frontier solver. |
| S1005 | [plurano/golusoris — core/codec/jcs/jcs.go](https://github.com/plurano/golusoris/blob/ad7f580171c06bf021ef7d9e47b4d48b18da1582/core/codec/jcs/jcs.go) | RFC 8785 text canonicalization candidate, UTF-16 ordering, iterative depth bound 10000; not established equivalent to Archeion format. |
| S1006 | [plurano/cistula — tests/test_files.py](https://github.com/plurano/cistula/blob/eefc8fd726fce921f3d0af283e7ffad76e96def8/tests/test_files.py) | Inspected tests for duplicates, invalid numbers, strict parsing, writes and sync ordering; tests not executed. |
| S1007 | [plurano/cistula — src/cistula/digest.py](https://github.com/plurano/cistula/blob/eefc8fd726fce921f3d0af283e7ffad76e96def8/src/cistula/digest.py) | File, bytes and text SHA-256 public functions; no need for a new Python hashing wrapper. |

## Phase XXXIX — Discovery pass A (targeted follow-up)

| ID | Source | What it establishes / limitation |
|---|---|---|
| S1008 | [Grain Dryer Production, ModHub](https://farming-simulator.com/mod.php?mod_id=314888&title=fs2025) | Author describes auger handling and distinct dry-grain outputs; volumetric recipe is not a mass or energy balance. |
| S1009 | [Grain Dryer Pack, ModHub](https://farming-simulator.com/mod.php?filter=console&mod_id=311587&title=fs2025) | Fuel-input recipe variants, separate outputs and selling point; no physical dryer dynamics established. |
| S1010 | [Square Silos, ModHub](https://www.farming-simulator.com/mod.php?mod_id=321581&title=fs2025) | Describes ordinary silo behavior rather than actual drying; decorative bioheat-related sales point is not measured heat supply. |
| S1011 | [Seed Cleaner 1200-CP, ModHub](https://www.farming-simulator.com/mod.php?country=si&lang=en&mod_id=333813) | Emulated cleaning/drying/treatment, shared 1200 L/min advertised limit; probe aggregate capacity and native output semantics. |
| S1012 | [Seed Production Factory, ModHub](https://www.farming-simulator.com/mod.php?mod_id=333361&title=fs2025) | Author describes regular and rush recipe orders; no guarantee of actual deadline, germination or lot certification. |
| S1013 | [Agro Realistic, ModHub](https://www.farming-simulator.com/mod.php?country=gb&lang=en&mod_id=371987) | October 2026 rule pack: online farm member for AI workers, inactivity disconnect, animal transport, economic and vehicle restrictions. Integration not tested; no bypass. |
| S1014 | [To Pasture And Back, ModHub](https://www.farming-simulator.com/mod.php?country=hr&lang=en&mod_id=364007) | July 2026 author description: visual pasture relocation, feeding/breeding/production remain in barn, decorative fences, persistence and multiplayer; not authoritative physical herd custody. |
| S1015 | [University of Minnesota Extension — Drying wheat and barley](https://extension.umn.edu/agriculture/crop-production/small-grains/drying-wheat-and-barley) | Low-temperature and heated drying, spatial drying front, airflow, weather and fines influence; region and material specific, not a control specification. |
| S1016 | [Canadian Grain Commission — Grain sampling](https://www.canada.ca/en/grain-commission/services/grain-quality/grain-sampling.html) | Representative samples and sampling methods for lot-level grading; real certification and sample method require qualified personnel. |
| S1017 | [Canadian Grain Commission — Official Grain Grading Guide](https://www.canada.ca/en/grain-commission/services/grain-quality/official-grain-grading-guide.html) | Effective August 1 2026; separate grain-specific grade factors and procedures. Landing page only; full guide not reviewed. |
| S1018 | [ISTA International Rules for Seed Testing](https://www.seedtest.org/en/publications/international-rules-seed-testing.html) | Sampling, seed lot testing and reporting framework, annual editions. 2027 edition listed; actual applicable edition and access must be checked; no normative text assessed. |
| S1019 | [WOAH Terrestrial Animal Health Code 2024 chapter 4.2](https://www.woah.org/fileadmin/Home/eng/Health_standards/tahc/2024/en_chapitre_ident_traceability.htm) | Archived 2024 guidance on animal identity, movements, establishments and linked product traceability; current edition and national requirements unverified. |
| S1020 | [Wilms et al. 2024 — How do grazing beef and dairy cattle respond to virtual fences?](https://pubmed.ncbi.nlm.nih.gov/38619181/) | Review of cattle learning and welfare; authors identify need for longer/intensive-system research; no real collar controls or recommended stimuli. |
| S1021 | [OSHA 29 CFR 1910.272 grain handling facilities](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.272) | US scope-specific public rule: dust hazards, entry and work authorization, isolation, equipment safeguards. No applicability or safety certification inferred. |
| S1022 | [UK HSE workplace safety and welfare in agriculture](https://www.hse.gov.uk/agriculture/topics/welfare.htm) | Confined-space hazards across silos, stores, slurry and workshops; avoidance and competent safe system of work, not autonomous authorization. |
| S1023 | [Canada grain moisture shrinkage order SOR/2018-176](https://www.laws.justice.gc.ca/eng/regulations/SOR-2018-176/page-1.html?wbdisable=true) | Scoped prescribed calculation for qualifying artificial drying at licensed elevators; not a universal commercial or physical rule. |
| S1024 | [Oklahoma State University Extension — Aeration and Cooling of Stored Grain](https://extension.okstate.edu/fact-sheets/aeration-and-cooling-of-stored-grain) | Aeration for cooling distinct from drying; moisture exchange depends on equilibrium and airflow; no universal setpoints adopted. |

## Phase XL — Discovery pass B (targeted follow-up)

| ID | Source | What it establishes / limitation |
|---|---|---|
| S1025 | [GIANTS FS25 Washable v1.20.0.0](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=78&class=821&version=engine) | Documented dirt/wetness, visual shader state, node-specific amounts and allowed wash types. cleanVehicle changes those amounts; not evidence of biological or chemical decontamination. |
| S1026 | [Automatic Washing System, ModHub](https://www.farming-simulator.com/mod.php?mod_id=323942&title=fs2025) | Author advertises drive-in wash cycle with manual activation; second cycle may be needed for dirt. Runtime unverified, no hygiene claim. |
| S1027 | [Washing Station, ModHub](https://www.farming-simulator.com/mod.php?mod_id=361140&title=fs2025) | Author states native pressure washer must be placed separately. Placeable alone does not establish a functional cleaning capability. |
| S1028 | [CFIA — National Farm-Level Biosecurity Planning Guide](https://inspection.canada.ca/en/plant-health/invasive-species/biosecurity/guide) | Shared equipment, contractor access, biosecurity zones and equipment-use records; guidance context, not an automated farm entry clearance. |
| S1029 | [NSW Government — Vehicle and machinery hygiene](https://www.nsw.gov.au/regional-and-primary-industries/biosecurity/weeds/vehicle-and-machinery) | Identifies weed transfer on machinery and different contact surfaces. Region-specific guidance; no universal cleaning procedure. |
| S1030 | [UF/IFAS — Sprayer Cleanout Procedures](https://ask.ifas.ufl.edu/publication/PI291) | Residue in multiple components can damage later crops; equipment-specific and label-specific requirements. No real chemical process prescribed. |
| S1031 | [Purdue Extension — Removing Herbicide Residues from Agricultural Application Equipment](https://ag.purdue.edu/department/extension/ppp/resources/ppp-publications/mobile/ppp-1081.html) | Residual material trapped in components and carryover between equipment; cleanliness cannot be established by appearance or one global state. |
| S1032 | [FDA GFI 272 — Practices to Prevent Unsafe Contamination of Animal Feed from Drug Carryover](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/cvm-gfi-272-practices-prevent-unsafe-contamination-animal-feed-drug-carryover) | US final guidance January 2023 on unintended carryover in manufacturing/distribution. Not a feed formulation, dosing or compliance recommendation. |
| S1033 | [CFIA — Sequencing guideline for management of drug and veterinary health product carryover](https://inspection.canada.ca/en/animal-health/livestock-feeds/national-inspection-program/medication-sequence) | Context-specific eligibility of production sequences and equipment cleanout. No legal transfer or allowable residue values inferred. |
| S1034 | [CFIA — Validating equipment cleanout procedures](https://inspection.canada.ca/en/animal-health/livestock-feeds/inspection-program/equipment-cleanout) | Separates validation, representative testing and monitoring; equipment/process changes can trigger revalidation. Scope of applicable regulations requires separate review. |
| S1035 | [Commission Notice C/2026/1807 — Guidance for homogeneity and cross-contamination in feed](https://eur-lex.europa.eu/eli/C/2026/1807/oj/eng) | March 2026 EU guidance; test design and verification scope. HTML screen only, no full legal assessment. |
| S1036 | [Regulation (EC) No 183/2005 — feed hygiene](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32005R0183) | Original act and annexes address facility/equipment hygiene, contamination, storage and distribution. Current consolidated text and applicable exemptions require review. |
| S1037 | [Allahverdi and Allahverdi, 2026 — Fourth comprehensive review of scheduling problems with setup times](https://doi.org/10.1016/j.ejor.2026.03.041) | Review of 2015–2024 shop scheduling research, sequence-dependent and family-based setups; abstract screen, not full review. |
| S1038 | [FAO — Water quality for agriculture](https://www.fao.org/4/t0234e/T0234E01.htm) | Root-zone salt accumulation, infiltration, leaching and crop/soil context. Water volume is not dissolved ion mass; no universal irrigation criteria adopted. |
| S1039 | [FAO Soils Portal — Technical issues of salt-affected soils](https://www.fao.org/soils-portal/soil-management/management-of-some-problem-soils/salt-affected-soils/more-information-on-salt-affected-soils/technical-issues/en/) | Salinity and sodicity are distinct soil conditions, with different physical effects; analysis required; no generic conversion from conductivity to ion-specific mass. |
| S1040 | [Bailey et al. 2019 — A salinity module for SWAT](https://hess.copernicus.org/articles/23/3155/2019/hess-23-3155-2019-assets.html) | Published SWAT-Salt research and linked model code; watershed-scale salt ion transport via multiple hydrological fluxes. Abstract/asset page screened; not an adopted dependency or calibrated field model. |
| S1041 | [Bailey and Hosseini 2023 — SWAT-MODFLOW-Salt](https://doi.org/10.1016/j.envsoft.2022.105566) | Research on coupled stream-aquifer salt transport and precipitation/dissolution. Abstract only, actual deployment and applicability unverified. |

## Phase XLI — engineering discovery C

| ID | Source | What it establishes / limitation |
|---|---|---|
| S1042 | [Soil Compaction, ModHub](https://www.farming-simulator.com/mod.php?mod_id=368629) | August 2026 description of wheel/track compaction, yield effect, soil conditions and recovery. No physical calibration or runtime tests. |
| S1043 | [Real Vehicle Dynamics, ModHub](https://farming-simulator.com/mod.php?mod_id=375503&title=fs2025) | November 2026 author describes presets and explicit provider selection for wheels/pedals; AI untouched according to author. Verify scope and actual effects. |
| S1044 | [Vertical and horizontal stresses from a lightweight autonomous field robot during repeated wheeling (2023)](https://www.sciencedirect.com/science/article/pii/S0167198723001575) | Field experiment on one robot, two configurations, ten passes, one soil condition; dynamic load variation and measured peak stress discrepancy. Abstract screen only. |
| S1045 | [Assessing soil compaction risk: identifying the optimal measure of effective load in multi-pass conditions (2026)](https://doi.org/10.1016/j.jterra.2026.101125) | 20 field trials in NW Germany; cumulative loads fit displacement better than max load in evaluated model. No universal risk rule. |
| S1046 | [Soil structure response to field traffic: effects of traction and repeated wheeling (2021)](https://doi.org/10.1016/j.still.2021.105128) | Field experiment distinguishes passive repeated traffic and traction; soil-specific response. No general quantitative transfer. |
| S1047 | [Kim et al. 2026 — Fatigue life evaluation and research trend in agricultural machinery](https://www.agroengineering.org/jae/article/view/1928) | Review abstract: variable loads, stress/strain acquisition, cycle classification, mean stress, damage and coupled simulation. No full review or life predictions. |
| S1048 | [Digital twin-based approaches for agricultural machinery damage prediction and maintenance: a review](https://academic.oup.com/jcde/article/12/10/87/8262896) | Review section on additive repair and material/geometry/repair-process limits; no process qualification. |
| S1049 | [A Review of Fault Diagnosis and Intelligent Operations and Maintenance for Agricultural Machinery (2026)](https://pmc.ncbi.nlm.nih.gov/articles/PMC13568347/) | Repair/replace/remanufacture distinctions and separate acceptance of restored geometry, function, strength and safeguards. Review section, not a regulatory determination. |
| S1050 | [ISO 1101:2017](https://www.iso.org/standard/66777.html) | Catalogue scope of geometrical product specifications including orientation, form, location and run-out. Normative text not assessed. |
| S1051 | [ISO 21940-11:2016](https://www.iso.org/standard/54074.html) | Catalogue scope of rigid rotor balancing and residual unbalance. Amendment listed; complete normative review outstanding. |
| S1052 | [NIST — Digital Thread for Manufacturing](https://www.nist.gov/programs-projects/digital-thread-manufacturing?trk=public_post_comment-text) | Completed program page updated August 2026; STEP/PMI/GD&T conformance test work and provenance. No selected implementation or interchange claim. |
| S1053 | [RFC 4428 section 7.4.1 — SRLG disjointness](https://www.rfc-editor.org/rfc/rfc4428.html) | Telecom shared-risk group concept, not a farm-infrastructure standard. Transfer only as an abstract scenario representation. |
| S1054 | [NIST Alternatives for Resilient Communities (ARC)](https://www.nist.gov/services-resources/software/nist-alternatives-resilient-communities-arc-tool) | October 2026 beta tool for screening alternatives given hazards, interdependencies and goals. Not executed or selected. |
| S1055 | [NIST Community Resilience Planning Guides](https://www.nist.gov/community-resilience/planning-guide) | Planning and recovery goals, infrastructure dependencies and cascading impacts. Public HTML page; no complete guide or farm validation. |

## Phase XLII — reproductive resources and circular lifecycle discovery D

| ID | Source | What it establishes / limitation |
|---|---|---|
| S1056 | [Basic Production-Pack crossplay, ModHub](https://www.farming-simulator.com/mod.php?filter=console&mod_id=344470&title=fs2025) | Separate package from S203; listing expressly excludes compost spreading without additional scripting. No runtime verification. |
| S1057 | [SeedProduction, ModHub](https://www.farming-simulator.com/mod.php?mod_id=317826&title=fs2025) | Advertised wheat/herbicide game recipe, not actual seed quality or real seed treatment instructions. |
| S1058 | [Food Mixer And Silo, ModHub](https://www.farming-simulator.com/mod.php?mod_id=342847&title=fs2025) | Multiple alternative game feed recipes; no nutrient equivalence established. |
| S1059 | [Animalic Food, ModHub](https://www.farming-simulator.com/mod.php?mod_id=337612&title=fs2025) | Configurable food-group and production coefficients; author explicitly excludes changing base quantities or registering additional mixer feed types. No runtime test. |
| S1060 | [Compost Production Pack, ModHub](https://www.farming-simulator.com/mod.php?code=NPLAY&mod_id=319065) | Map-dependency-dependent fertilizer/PF integration and configurable compost fill types; listing not effect verification. |
| S1061 | [Recycling Center, ModHub](https://www.farming-simulator.com/mod.php?mod_id=315016) | Reception and physical lift/unloading infrastructure, placement constraints. Listing does not establish material recovery or actual recycling. |
| S1062 | [Framework for assessing genetic variation in livestock using demographic, pedigree and genomic measures (2026)](https://pubmed.ncbi.nlm.nih.gov/42095021/) | April 2026 review differentiates measures and limitations; abstract only; not a breeding policy or genetic model for all species. |
| S1063 | [ICAR — Parentage recording methods](https://wiki.icar.org/index.php/General_Rules%3A_Parentage_recording_methods) | Genetic and recipient dams, recorded birth and service identity, parentage verification. Scope-specific guidance; no automatic breeding authorization. |
| S1064 | [OECD Seed Schemes](https://www.oecd.org/en/topics/seeds.html) | Varietal certification, country authorities and July 2026 variety list; not evidence that any particular seed lot is certified. |
| S1065 | [UF/IFAS — Producing and Saving Open-Pollinated Seeds](https://ask.ifas.ufl.edu/publication/EP647) | Explains difference between F1 hybrids and subsequent saved seed; species- and population-dependent; no universal yield penalty. |
| S1066 | [FAO Plant Treaty — Farmers' Rights](https://www.fao.org/plant-treaty/areas-of-work/farmers-rights/promote/en) | Saving, exchange and use subject to national law; no inference of unrestricted rights for any variety. |
| S1067 | [FAO — Compound feed formulation](https://www.fao.org/4/s4314e/s4314e06.htm) | Least-cost formulation with ingredient analyses, specifications and animal needs; aquaculture context; no actual recipe adopted. |
| S1068 | [US EPA AgSTAR — How Does Anaerobic Digestion Work?](https://www.epa.gov/agstar/how-does-anaerobic-digestion-work) | Distinguishes feedstocks, biogas and solid/liquid digestate; uses depend on treatment and quality. No actual process control or universal recovery yield. |
| S1069 | [Commission Directive (EU) 2026/288](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32026L0288) | February 2026 RENURE amendment; scoped material and environmental criteria, national implementation needed. No application quantities adopted. |
| S1070 | [Commission — proposed liquid digestate flexibility, 19 October 2026](https://environment.ec.europa.eu/news/commission-proposes-more-flexibility-liquid-digestates-2026-10-19_en) | Proposal to extend scope, not adopted legal permission; track separately from S1069. |
| S1071 | [EU Waste Framework Directive, consolidated 16 October 2025](https://eur-lex.europa.eu/legal-content/en/ALL/?uri=CELEX%3A02008L0098-20251016) | Waste hierarchy, separate by-product and end-of-waste conditions, lifecycle context. Local applicability and actual material classification remain unqualified. |
| S1072 | [FAO — Assessment of agricultural plastics and their sustainability (2021)](https://www.fao.org/family-farming/detail/en/c/1711611/) | Publication description covers agricultural plastics, benefits, alternatives and end-of-life tradeoffs; underlying book not reviewed. |
| S1073 | [European Commission Environmental Footprint recommendation corrigendum](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32021H2279R%2801%29) | Multifunctional-process subdivision, system expansion and allocation hierarchy; not an automatically applicable LCA method or a certified result. |
| S1074 | [Unload Potato Seeders, ModHub](https://www.farming-simulator.com/mod.php?mod_id=326817) | Advertised choice to unload as potatoes or seed; material reclassification is a provider effect, not genetic or seed-quality evidence. |

## Phase XLIII — cold chains, traceability, ergonomics and service discovery E

| ID | Source | What it establishes / limitation |
|---|---|---|
| S1075 | [Cold Storage, ModHub](https://www.farming-simulator.com/mod.php?mod_id=372443&title=fs2025) | November 2026 listing: pallet storage, adjustable unload points, visual mist and solar option; no verified thermal behavior. |
| S1076 | [Dairy Production, ModHub](https://www.farming-simulator.com/mod.php?mod_id=320369&title=fs2025) | Yogurt/ice cream and other recipe outputs, physical pallets and shop; no process safety or refrigeration validation. |
| S1077 | [Small Farm Dairy, ModHub](https://www.farming-simulator.com/mod.php?mod_id=325635&title=fs2025) | Hand-liftable packages, fill door interlock and parallel lines; exact native effects and physical ergonomic implications unqualified. |
| S1078 | [Milk/Water Transport On 3 Point Support Platform, ModHub](https://www.farming-simulator.com/mod.php?mod_id=309178&title=fs2025) | Small-scale milk collection and game capacity; collection history, cooling and actual milk quality not established. |
| S1079 | [Mobile Workshop, ModHub](https://www.farming-simulator.com/mod.php?mod_id=307091&title=fs2025) | Opens standard workshop interface near a vehicle; does not demonstrate technician travel, equipment or physical parts consumption. |
| S1080 | [Cold chain optimisation models: a systematic literature review (2025)](https://doi.org/10.1016/j.cie.2025.110972) | Research on temperature-dependent degradation, transport and optimization. Models vary by product and assumptions; no calibrated thresholds adopted. |
| S1081 | [Shelf Life of Food Products: From Open Labeling to Real-Time Measurements](https://doi.org/10.1146/annurev-food-030117-012433) | Kinetics and dynamic temperature profiles for quality prediction; product-specific data and validation needed. |
| S1082 | [Managing Perishables with Time and Temperature History](https://doi.org/10.1111/poms.12209) | Inventory decision research using time-temperature history; model context and stochastic demand matter, no universal policy. |
| S1083 | [UNECE ATP text and status of the agreement](https://unece.org/transport/road-transport/text-and-status-agreement) | Official index lists version effective 25 August 2026. Agreement and national applicability require full review; no limits adopted. |
| S1084 | [FAO/WHO Codex codes of practice catalogue](https://www.fao.org/fao-who-codexalimentarius/codex-texts/codes-of-practice/en/) | CXC 1-1969 (last modified 2022) and commodity-specific hygiene codes; catalogue only, not full hazard assessment. |
| S1085 | [FDA Food Traceability Final Rule](https://www.fda.gov/food/food-safety-modernization-act-fsma/fsma-final-rule-requirements-additional-traceability-records-certain-foods) | CTEs and KDEs scoped to covered foods/entities. FDA describes proposed July 2028 date and congressional non-enforcement direction before 20 July 2028; distinguish proposal, rule and enforcement. |
| S1086 | [Regulation (EC) No 178/2002 consolidated 1 January 2026](https://eur-lex.europa.eu/eli/reg/2002/178/2026-01-01/eng) | Articles 18–19: traceability and withdrawal/recall obligations. Consolidation is documentation; applicability and authoritative amendments require separate review. |
| S1087 | [NIOSH Simple Solutions: Ergonomics for Farm Workers](https://www.cdc.gov/niosh/docs/2001-111/) | Agricultural manual-task ergonomics reference; no universal exposure limit or game-derived injury estimate. |
| S1088 | [HSE Agriculture — vibration](https://www.hse.gov.uk/agriculture/topics/vibration.htm) | Occupational vibration and task, equipment, speed and exposure context. No clinical assessment or thresholds applied. |
| S1089 | [Directive 2002/44/EC](https://eur-lex.europa.eu/eli/dir/2002/44/oj/eng) | Vibration exposure assessment distinguishes hand-arm and whole-body, weighted axes and time. National implementation and actual measurements needed. |
| S1090 | [ISO/FDIS 2631-1, edition 3](https://www.iso.org/standard/85768.html) | ISO catalogue shows final draft under development, intended to replace 1997 edition; not an adopted standard as of screened listing. |
| S1091 | [Analysis of Human Vibrations Generated During Reduced Tillage That Affect the Operator of an Agricultural Tractor (2026)](https://www.mdpi.com/2624-7402/8/5/176) | Field measurement compares tillage conditions and weighted seat axes; scoped experimental observations, not universal tractor exposure. |
| S1092 | [A model-based survey on operational planning of technician-based after-sales field services (2026)](https://doi.org/10.1007/s00291-026-00865-y) | June 2026 review calls for coupling routing and inventory decisions for equipment/tools/parts; transfer to agricultural service networks needs validation. |
| S1093 | [A metaheuristic based on tabu search for solving a technician routing and scheduling problem (2021)](https://doi.org/10.1016/j.cor.2020.105079) | Parts inventory, depot visits, service windows and bounded comparison with exact method; benchmark assumes effectively infinite depot stock, unlike new finite-stock fixture. |
| S1094 | [Hybrid Value Function Approximation for Solving the Technician Routing Problem with Stochastic Repair Requests (2024)](https://doi.org/10.1287/trsc.2022.0434) | Joint technician routing and spare-part stocking under uncertain requests; future baseline candidate, not reproduced. |

## Phase XLIV — environmental hazards and recovery

| ID | Source | Scope and limitations |
|---|---|---|
| S1095 | [GIANTS FS25 weather announcement (2024)](https://www.farming-simulator.com/newsArticle.php?news_id=552LS25) | Hail and twisters affect exposed assets and crops in advertised gameplay. Descriptive, not a native API or physics measurement. |
| S1096 | [Disaster Control, ModHub (2026-10-27)](https://www.farming-simulator.com/mod.php?mod_id=375721&title=fs2025) | Individually enables/disables hail and twister effects; PC/Mac listing only, exact provider interaction untested. |
| S1097 | [GIANTS FS25 changelog](https://farming-simulator.com/changelogs/fs25.php) | Documents a fix for hail damage applied to cultivated fields; effect behavior is build-sensitive; not an installed census. |
| S1098 | [IPCC AR6 WGI chapter 11, section 11.8](https://www.ipcc.ch/report/ar6/wg1/chapter/chapter-11/) | Concurrent, sequential, preconditioned and spatially compounding hazards; dependence can increase or decrease risk. Not local farm predictions. |
| S1099 | [ECMWF forecast user guide: probability](https://confluence.ecmwf.int/spaces/FUG/pages/673550806/Section%2B7.1%2BConsideration%2Bof%2Bprobability?src=contextnavpagetreemode) | Combined event probabilities need joint ensemble data; finite-member frequencies and calibration limits. No forecasts fetched. |
| S1100 | [USGS Flood Inundation Mapper](https://apps.usgs.gov/fim/) | Hydraulic assumptions and uncertainty of inundation boundaries; mapped extent cannot establish passage safety. |
| S1101 | [Copernicus EMS rapid mapping portfolio](https://mapping.emergency.copernicus.eu/about/rapid-mapping-portfolio/) | Separates first estimates, extent delineation, damage grading and updated monitoring; no actual map downloaded. |
| S1102 | [UNDRR disaster risk terminology](https://www.undrr.org/terminology/disaster-risk) | Risk depends on hazard, exposure, vulnerability and capacity; scope-specific assessment, not a prescribed formula. |
| S1103 | [UNDRR–ISC hazard classification review (2025)](https://www.undrr.org/publication/documents-and-publications/hazard-definition-and-classification-review-technical-report) | Catalogue of 281 hazards across eight types; research taxonomy, not universal support; linked report not read. |
| S1104 | [WMO impact-based forecasting and warning services (2022)](https://public.wmo.int/resources/wmo-bulletin/wmo-bulletin-vol-71-1-2022/communicating-life-saving-action-enhancing-messaging-early-warnings-systems) | Combine hazard, exposure and vulnerability; warnings support decisions, not autonomous physical authority. |
| S1105 | [OASIS Common Alerting Protocol 1.2 (2010)](https://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2.html) | Alert status, area, time and references for update/cancel; exercise/test/draft distinct from actual. HTML scope inspected, not full conformance. |
| S1106 | [FAO damage and loss computation training](https://elearning.fao.org/course/view.php?id=644) | Production damage, production loss and asset damage accounting; avoid unscoped monetary aggregation. Course landing page only. |
| S1107 | [FEMA USFA NIMS resource management](https://www.usfa.fema.gov/a-z/nims/resource-management.html) | Preparedness, typed resources, mutual aid, mobilization and demobilization; US incident-management example, not response instruction. |
| S1108 | [USDA RMA insurance plans](https://www.rma.usda.gov/about-crop-insurance/managing-farm-risk/insurance-plans) | Area-based coverage may not pay for individual loss; rainfall index distinct from farm observations. Not pricing or coverage advice. |
| S1109 | [USDA RMA PM-26-053 (2026-09-08)](https://www.rma.usda.gov/policy-procedure/bulletins-memos/product-management-bulletin/pm-26-053-rainfall-index-crop) | Rainfall Index changes effective from 2027 crop year, specified Annual Forage basic-provision changes from 2028. Policy versions and exceptions matter; no adjudication. |

## Phase XLV — territorial and multi-property discovery

| ID | Source | Evidence and limits |
|---|---|---|
| S1110 | [Farmland Marketplace ModHub](https://www.farming-simulator.com/mod.php?mod_id=369241) | Advertised multiplayer bilateral sale, leasing, counteroffers, atomic parcel bundles and separate ownership/use. No runtime or source verification. |
| S1111 | [Advanced Leasing System ModHub (2026-11-17)](https://www.farming-simulator.com/mod.php?mod_id=374222) | Advertised field and factory offers; owner access lost when seeking tenant, lease/payment starts on acceptance. Distinct state transitions; no runtime verification. |
| S1112 | [Field Leasing ModHub](https://www.farming-simulator.com/mod.php?mod_id=338381) | Monthly fees and configurable minimum term; provider-specific contract semantics only. |
| S1113 | [Farmland Auctions ModHub](https://www.farming-simulator.com/mod.php?mod_id=357191&title=fs2025) | NPC/multiplayer bidding and optional exclusive acquisition channel; no automatic bidding rights. |
| S1114 | [Sell Land Anyway ModHub](https://farming-simulator.com/mod.php?mod_id=363354&title=fs2025) | Advertised sale with placeables transferring to spectator farm without compensation; reconcile affected assets, not universal behavior. |
| S1115 | [ISO 19152-1:2024 LADM generic conceptual model](https://www.iso.org/standard/81263.html) | Catalogue scope: parties, administrative units, rights, responsibilities, restrictions, spatial units and sources/versioning. Full text not inspected. |
| S1116 | [ISO 19152-2:2025 LADM land registration](https://www.iso.org/standard/81264.html) | Catalogue scope: registration including elements above/below surface; not a title adjudication or national compliance mechanism. |
| S1117 | [FAO voluntary tenure guidelines scope](https://www.fao.org/land-water/land/land-governance-and-planning/land-resources-planning-toolbox/detail/voluntary-guidelines-on-responsible-governance-of-tenure-of-land-fisheries-and-forests-in-the-context-of-national-food-security-%28vggt%29/en) | Voluntary guidance covering land, fisheries and forests, customary rights and governance; explicitly excludes water and mineral rights. Landing page screened. |
| S1118 | [FAO water tenure](https://www.fao.org/land-water/water/governance/water-tenure/en) | Water-use rights, permits, customary arrangements and ecosystem flow considerations; no jurisdiction-specific allocation rule. |
| S1119 | [FAO real water savings guidance (2021)](https://www.fao.org/family-farming/detail/en/c/1447785/) | Distinguishes withdrawal reductions from reductions in consumption and nonrecoverable return flows; basin boundaries matter. Summary screened. |
| S1120 | [Irrigated Systems Accounting (2023)](https://doi.org/10.1016/j.agwat.2023.108437) | Abstract: depletion-based accounting, expansion/reuse areas and reallocation. No numerical results reproduced or model selected. |
| S1121 | [Multi-cooperative machinery scheduling with continuous workload (2026)](https://doi.org/10.3390/agriculture16010136) | Continuous cross-cooperative workload allocation and fragmentation/transfer cost; homogeneous deterministic fleet limits. Candidate method not selected. |
| S1122 | [De Toro and Hansson — Machine cooperation case study in Sweden](https://research.slu.se/en/publications/machine-cooperation-a-case-study-in-sweden/) | Six farms, pooled machinery, long-horizon timeliness and cost simulation; local case not transferable savings. |
| S1123 | [FAO land consolidation: comprehensive rural planning](https://www.fao.org/4/y4954e/y4954e06.htm) | Parcel/right inventory, participant review, roads, drainage, habitat and broader rural development; procedural example, not authority to reassign land. |
| S1124 | [Ricketts et al. 2008 — landscape and pollination](https://pubmed.ncbi.nlm.nih.gov/18294214/) | Synthesis of 23 studies; distance-related pollinator richness/visitation patterns, weaker general evidence for yield response. No universal distance function. |
| S1125 | [Dainese et al. 2019 — biodiversity-mediated crop services](https://pubmed.ncbi.nlm.nih.gov/31663019/) | Global synthesis linking biodiversity to pollination/pest control and crop outcomes; not a local forecast or causal claim for specific parcels. |
| S1126 | [Field sizes and future farmland biodiversity (2020/2021)](https://pubmed.ncbi.nlm.nih.gov/33519969/) | Field-size economic and biodiversity tradeoffs in European landscapes; motivates multiobjective scenario evaluation. |
| S1127 | [USDA NRCS From Field to Stream (2026)](https://www.nrcs.usda.gov/conservation-basics/water/news/from-field-to-stream-how-farmers-and-ranchers-are-protecting-water) | Edge-of-field measurements, downstream nutrients/sediment and watershed conservation; agency overview, not a transport model. |
| S1128 | [Cooperative/non-cooperative river allocation study (2022)](https://pmc.ncbi.nlm.nih.gov/articles/PMC8901762/) | Case-specific game-theoretic allocation and Shapley sharing, comparison with alternatives. No allocation or legal recommendation. |
| S1129 | [Multi-objective multi-cooperative machinery scheduling (2026)](https://www.mdpi.com/2227-9717/14/13/2181) | Models cost, timeliness and workload imbalance separately; homogeneous fleet and stated scheduling assumptions. No performance extrapolation. |


## Phase XLVI — distributed sensing and observability

| ID | Source | Scope and limitation |
|---|---|---|
| S1130 | [Yield Tracker ModHub, v1.1.0.0 (2026-11-05)](https://www.farming-simulator.com/mod.php?country=se&lang=en&mod_id=326441) | Advertised harvest-event attribution fixes for unloading, trailer changes and recounted ground material; stable crop names; singleplayer PC/Mac only. No source/runtime qualification. |
| S1131 | [FS25 FarmMonitor repository and README](https://github.com/Cypris2010/FS25_FarmMonitor) | Read-only Lua JSON file export and Go dashboard; different advertised data cadences (10 s and field data 60 s). README screened only, no pin, license or runtime review; not another required exporter. |
| S1132 | [OGC SensorThings API 2.0, 23-019 (2026-11-04)](https://docs.ogc.org/is/23-019/23-019.html) | Approved published specification: phenomenon/result/valid times, proximate/ultimate features and server-assigned phenomenon time on missing client timestamp. Retain assignment provenance; not physical timestamp proof. Extends S361. |
| S1133 | [OGC Observations, Measurements and Samples, 20-082r4](https://docs.ogc.org/as/20-082r4/20-082r4.html) | Observation and sampling model; sample collection, lab processing, simulation applicability and result availability can differ. Complements S360. Selected sections screened, no conformance claim. |
| S1134 | [NIST Policy on Metrological Traceability](https://www.nist.gov/calibrations/traceability) | Traceability belongs to the measurement result, documented calibration chain with uncertainties, not instrument identity alone; traceability does not guarantee fitness for intended use. |
| S1135 | [NIST TN 1297 Appendix A — propagation of uncertainty](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty) | First-order uncertainty propagation explicitly includes covariance terms; linear combination example is exact under stated finite assumptions. No general linearization validity claim. |
| S1136 | [Julier and Uhlmann (1997), covariance intersection](https://doi.org/10.1109/acc.1997.609105) | Abstract screened via bibliographic record: consistent fusion under unknown cross-correlation under method assumptions. Full derivation and implementation not qualified. |
| S1137 | [Distributed multisensor data fusion under unknown correlation and inconsistency (2017)](https://www.mdpi.com/1424-8220/17/11/2472) | Review of covariance intersection and other approaches; source inconsistency and unknown dependence separate concerns. No solver selected. |
| S1138 | [Bopardikar (2021), randomized sensor placement](https://doi.org/10.1016/j.automatica.2020.109340) | Abstract/preview: linear dynamical system observability Gramian, randomized placement, probabilistic bounds and comparisons. Not evidence for agricultural sensor deployment. |
| S1139 | [Yamada et al. (2023), efficient sensor node selection](https://pubmed.ncbi.nlm.nih.gov/37447809/) | Linear discrete-time sensor selection via observability Gramian; independent identically distributed noise assumption. Candidate optimization and scalability comparison only. |
| S1140 | [NASA NSIDC SMAP enhanced L3 V6 (2023)](https://nsidc.org/data/spl3smp_e/versions/6) | Daily composite surface moisture estimates posted to 9 km EASE-Grid; not 9 km independent footprints or local root-zone sensor. Dataset citation DOI 10.5067/M20OXIZHY3RJ; no data downloaded. |
| S1141 | [NSIDC SMAP product latencies (updated October 2025)](https://nsidc.org/data/user-resources/help-center/what-are-latencies-smap-radiometer-data-sets) | Published acquisition-to-generation latency differs by product; use actual publication/availability times in online evaluation, not acquisition date alone. |
| S1142 | [SMAP retrieval accuracy and core validation sites (2021)](https://journals.ametsoc.org/view/journals/hydr/22/5/JHM-D-20-0038.1.xml) | Spatial/time matching and site-specific upscaling of calibrated in-situ measurements to grid support; quality flags and residual representativeness uncertainty. Specific study. |
| S1143 | [University of Minnesota Extension — soil moisture sensors](https://extension.umn.edu/natural-resources/conservation/agricultural-soil-and-water/irrigation/soil-moisture-sensors-for-irrigation-scheduling) | Field sensor depth/location and soil-specific management zones; installation affects representativeness. No universal placement or irrigation advice adopted. |
| S1144 | [Apache Flink timely stream processing](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/time/) | Event versus processing time, bounded waiting and late elements; separate immutable as-of decision record and revised historical projection. Design reference only, no Flink dependency. |
| S1145 | [LoRaWAN capacitive soil and groundwater sensing (2026)](https://www.mdpi.com/1424-8220/26/20/6558) | Field calibration and packet delivery in specific open and sugarcane terrain; depth and electrical conductivity affect measurements. Reported link performance not a general range guarantee or control link qualification. |

## Phase XLVII — health surveillance, temporal evidence and treatment lifecycle

| ID | Source | Scope and limitation |
|---|---|---|
| S1146 | [Crop Sensors, ModHub](https://www.farming-simulator.com/mod.php?country=en&lang=en&mod_id=371095&title=fs2025) | Equipment configurations and Precision Farming dependency; listing alone does not establish disease diagnosis or calibration. |
| S1147 | [Plant Protection Products Pack, ModHub](https://www.farming-simulator.com/mod.php?mod_id=304689&title=fs2025) | Game-defined herbicide/fertilizer containers and refill behavior; not actual chemistry or application guidance. |
| S1148 | [IPPC ISPM 6 — Surveillance](https://www.ippc.int/en/publications/guidelines-surveillance/) | Official scope and revised standard listing; surveillance-system requirements, not a validated FAE procedure. |
| S1149 | [IPPC ISPM 8 — Determination of pest status in an area](https://www.ippc.int/en/publications/determination-pest-status-area/) | Official catalogue: uncertainty, pest records, reporting categories, 2021 revision. Not an official status determination. |
| S1150 | [WOAH Terrestrial Code chapter 1.4 — Animal health surveillance](https://www.woah.org/fileadmin/Home/eng/Health_standards/tahc/current/en_chapitre_surveillance_general.htm) | Current online chapter: objective, population, sampling, case definition, temporal scope and representative evidence. No disease parameters or certification. |
| S1151 | [WOAH Codes and Manuals](https://www.woah.org/en/what-we-do/standards/codes-%20and-manuals/) | Terrestrial and aquatic codes, separate diagnostic manuals and previous editions. Catalogue only; applicable edition and competent authority required. |
| S1152 | [Holme and Saramäki, Temporal Networks (2012)](https://research.aalto.fi/en/publications/temporal-networks/) | Bibliographic record, DOI 10.1016/j.physrep.2012.03.001; temporal graph analysis candidate for record-based review, not a disease transmission model. |
| S1153 | [HRAC Global 2026 herbicide MoA classification](https://hracglobal.com/tools/2026-hrac-global-herbicide-moa-classification) | Updated versioned group classifications; product identity not mode identity; no product choice or use guidance inferred. |
| S1154 | [FRAC publications and 2026 code list](https://www.frac.info/publications) | Classification and sensitivity monitoring resources; catalogue screened, no detailed chemical or biological prescription. |
| S1155 | [IRAC mode of action classification](https://irac-online.org/mode-of%20action/classification-online/) | Technical group framework and caveat concerning cross-resistance across groups; no application schedule derived. |
| S1156 | [Regulation (EU) 2019/6, official journal text](https://eur-lex.europa.eu/eli/reg/2019/06/oj) | Article 108 distinguishes animal/group, treatment records, prescription and withdrawal period even if zero. Original act; current consolidation, amendments and applicability require review. No veterinary advice or release authorization. |
| S1157 | [FRAC MoA expert panel](https://www.frac.info/frac-teams/moa-expert-panel/) | Explicit distinction between technical classification and approval or endorsement; no inference of treatment eligibility. |

## Phase XLVIII — workforce, competence and organizational continuity

| ID | Source | Scope and limitation |
|---|---|---|
| S1158 | [Farm Limit Manager, ModHub](https://www.farming-simulator.com/mod.php?mod_id=372370&title=fs2025) | October 2, 2026 listing: per-farm AI worker, facility and contract caps; persisted, synchronized, administrator-controlled. Existing buildings not removed on lowering; actual active-job treatment must be verified. |
| S1159 | [Hire A Worker, ModHub](https://www.farming-simulator.com/mod.php?country=us&lang=en&mod_id=371959) | September 21, 2026 listing: commissioned field work, cost/time, recurring jobs, interruptions, supplies and logistics. Physical execution and exact effect ownership unverified. |
| S1160 | [GIANTS FS25 AIJobFieldWork scripting API](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=54&class=538&version=script) | Script 1.20.0.0: availability, start validation, native price per ms and task methods; no actual installed-build test. |
| S1161 | [GIANTS FS25 AIJobConveyor scripting API](https://gdn.giants-software.com/documentation_scripting_fs25.php?category=54&class=536&version=engine) | Script 1.20.0.0: job-specific native capability, limit/permission/in-use errors and different nominal price; not a payroll or integration guarantee. |
| S1162 | [Multi-skilling in scheduling problems, 2021](https://doi.org/10.1016/j.cie.2020.107004) | Review of multi-skill scheduling in several industries; model families, not a selected solver or farm effect. |
| S1163 | [Asif et al., Exploring tasks and challenges in human-robot collaborative systems, 2026](https://doi.org/10.1016/j.rcim.2025.103102) | Review emphasizes allocation, skill alignment, safety, trust and wellbeing in industrial environments; agricultural transfer needs evidence. |
| S1164 | [Campbell, two-stage stochastic scheduling of cross-trained workers](https://doi.org/10.1057/jors.2010.16) | First-stage staffing and demand-conditioned second-stage allocation; study-specific service-environment assumptions. |
| S1165 | [ISO 10015:2019 competence management and people development](https://www.iso.org/standard/10015) | Catalogue shows 2019 edition confirmed in 2025; guidance scope only, no normative review or competence certification. |
| S1166 | [ISO 30201:2026 human resources management systems](https://www.iso.org/standard/90923.html?browse=tc) | Published June 2026, scope includes worker development and deployment; no replacement of local labor arrangements, no compliance claim. |
| S1167 | [ISO 30401:2018 knowledge management systems](https://www.iso.org/standard/68683.html) | Published first edition with amendments; catalogue and scope screened, no normative implementation. |
| S1168 | [ISO/DIS 30401 draft revision](https://www.iso.org/standard/89436.html) | Second edition under development, close of voting September 2026; not an adopted replacement. |
| S1169 | [ISO 22301:2019 business continuity](https://www.iso.org/standard/75106.html?frame=0) | Published 2019 edition, one amendment; continuity management reference, not certification. |
| S1170 | [ISO/CD 22301 draft revision](https://www.iso.org/standard/93606.html) | Committee draft of third edition under development; not current published requirements. |
| S1171 | [HSE shift handover](https://www.hse.gov.uk/humanfactors/topics/shift-handover.htm) | Preparation, exchange and incoming cross-check; task-relevant information and responsibility continuity, not a native game or machine-safety qualification. |
| S1172 | [OSHA education and training](https://www.osha.gov/safety-management/education-training/) | Role-specific training, accessible communication, changing processes and worker participation; guidance, not a jurisdiction-independent legal rule. |
| S1173 | [HSE shift work good practice](https://www.hse.gov.uk/humanfactors/topics/good-practice-guidelines.htm) | Workload, rest, communication, training and shift design considerations; no numeric legal or personal fatigue limits adopted. |

# 01 — Research synthesis and prior art

## Executive assessment

AutoDrive and Courseplay are significant software systems with accumulated domain expertise. Their main opportunity is not changing languages, but replacing duplicated local reasoning with a common, observable world state and coordinated execution. Keep mature algorithms as references, and measure whether new code is actually better. A game automation rewrite should not reimplement existing real-world research without studying its assumptions.

## Source audit (verified via GitHub API)

| Repository | Snapshot | Lua files | Lua bytes | Testing evidence |
|---|---|---:|---:|---|
| AutoDrive | `8fc6741a4e5c4cd6dca1104076de124280355563` | 129 | 1,731,317 | No dedicated tests or workflows found in inspected tree |
| Courseplay | `518b0ea1467c50ab5b5c460f4d5a287285039310` | 277 | 3,131,117 | Unit tests, LuaUnit, mocks, CI and release workflows |

Counts include test and library Lua files; they are not effective source lines or performance measurements. AutoDrive MIT, Courseplay GPLv3 license files inspected [S01–S02].

| Finding | Evidence | Experiment |
|---|---|---|
| Sorted array priority queue | AutoDrive `scripts/Utils/SortedQueue.lua`: binary-search insert but array shifting and remove-first; `peek()` appears to call differently cased method and mutate count | Verify usage, differential queue tests, benchmark array vs heap |
| Open-set scan | `scripts/Modules/PathFinderModule.lua` around L2579 scans candidate scores | Heap, indexed open set, cache locality; compare paths and latency |
| Frame scheduler | `scripts/Manager/Scheduler.lua`: 3 s update, 2–8 pathfinder steps, 5 s delay for queued vehicles | Deadline/budget scheduler under 1/10/50/100 active machines |
| Local assignment | `scripts/Manager/HarvestManager.lua` around L301–347 chooses nearest eligible idle unloader by distance and marker match | Compare arrival time, fill forecast, downstream congestion and fleet assignment |
| Local collision checks | `scripts/Modules/CollisionDetectionModule.lua` compares route points and reverse sections | Shared time-space reservations, predict swept volumes; retain last-resort local stop |
| Cross-mod coupling | `scripts/ExternalInterface.lua` holds CP, autoload and AI callbacks | Explicit capabilities, operation lifecycle, ownership, idempotency |

Courseplay includes Hybrid A*, A*, Reeds–Shepp, Dubins, pure pursuit, pathfinder constraints, coverage decomposition and genetic block sequencing. Reuse the design knowledge, not necessarily the source. CP's machine implement controllers demonstrate the long tail of machine behavior [S02].

Reported failure scenarios: AutoDrive issues #565 (truck collisions), #607 (refill handoff), #617 (field return), #592 (forage harvester turn conflict), #580 (wheel-loader oscillation), #609 (sugarcane unload), #623 (consumables), #574 (multiplayer field point generation). Treat reports as candidate reproductions, not established root causes [S03].

## Existing FS25 ecosystem — reuse before replacement

| Component | What exists | FAE research decision |
|---|---|---|
| GIANTS built-in AI | AISystem road splines, navigation map and jobs documented [S04] | Probe actual accessible data; compare built-in routing, do not assume costmap export supports runtime use |
| AutoDrive | Road network, pickup/delivery, unloading, route editor | Import routes and markers; optional execution adapter; improve route discovery |
| Courseplay | Multi-machine fieldwork, bales, bunker silo work, specialty crops [S05] | Baseline for coverage, field tasks and implement behaviors |
| Workflow Manager | Configured CP/AD sequences, queues and support vehicles [S06] | Interoperability and orchestration baseline; differentiate autonomous task generation and replanning |
| VDTelemetry | JSON telemetry, XML commands and mod integrations [S07] | Reuse documented ideas and evaluate existing bridge; current command surface is not proof of arbitrary fleet control |
| Precision Farming 3.0 | Soil types, yield maps, soil sampling, tramlines, PWM, variable rates [S08] | Prefer adapter over duplicate crop/nutrient mods |
| Climate Profiles | Regional template-based weather and soil-wetness indicators [S09] | Compare optional weather sources; do not assume indicators are validated physical measurements |
| FieldJobPlanner, FarmDeck | Developers describe integrations in AD issues #622/#586 [S03] | Review actual release/code, license and interoperability before adoption |
| Cinematic Camera | Author reports multiplayer support [S10] | Investigate independent camera API and client lifecycle; not proof of multiple render outputs |

Further ecosystem inventory: Universal Autoload, baling/production mods, damage systems, crop rotation, realistic livestock, forestry tools, train mods, contractor/finance mods, map-specific triggers, DLC scripts. Discover authoritative source and version; classify by overlapping capability, not popularity. Do not install everything blindly or duplicate mechanics.

## Phase II updates

Expanded FS25 inventory, API findings and discovery procedure: [13](13-platform-and-coverage.md). Scientific synthesis and independent research methodology: [11](11-scientific-review.md). DTM forks, Universal Autoload, VDTelemetry/VDTerminal and optional realism mods are included in the expanded comparison and deduplication register. See [12](../design/12-deduplication.md) for canonical ownership/disposition. Research, code audits, licenses, benchmarks and integration must remain separate evidence types.

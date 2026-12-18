# 02 — Reality-gap engineering and state-of-the-art farming

## Policy: realism without fighting the simulator

A shared domain model distinguishes **observed state**, **inferred state**, **reference physics/agronomy**, and **predicted state**. Observed game state governs whether a game action is possible. Real-world models inform priorities and constraints where meaningful, but cannot change game state except through an explicit, documented extension. The same planner operates against a backend-provided action model. Do not pretend a virtual soil compaction score is actual game damage or a measured field property.

For each gap choose one or more treatments:

- ACCEPT: a harmless abstraction (e.g. simplified UI or time compression with consistent clock mapping).
- ADAPT: controller fits actual game behavior; no engine modifications.
- INTEGRATE: delegate to an existing, supported DLC/mod and observe its state.
- SHADOW: calculate extra domain state, report it, optionally influence planning. It does not override game state.
- EXTEND: optional legitimate game mod implements a consequential missing mechanic; explicit opt-in and save compatibility.
- DEFER: impossible, unverified, prohibited, too costly or low gameplay/research value.

Promote SHADOW → EXTEND only when an experiment demonstrates benefit, interfaces are stable, license and compatibility are acceptable, and players can understand/disable the feature. Never enable real-world risk limits as a false safety certification.

## Initial discrepancy register (hypotheses, not exhaustive game audit)

| Domain | Likely gap / uncertainty | Proposed treatment | Validation |
|---|---|---|---|
| Time | Game clock can accelerate while physics ticks operate differently | ADAPT; clock-domain model | Measure operation rates under pause, sleep, fast-forward, dedicated host |
| Vehicle dynamics | Turning, slip, mass and braking differ from measured real machinery | ADAPT; identify dynamics from game telemetry | Empty/full, wet/dry, slopes, reversing and articulation trials |
| Soil | Traffic compaction and traction may be absent, simplified or mod-dependent | INTEGRATE where present; SHADOW pass histories, axle load proxies, soil moisture; EXTEND if supported | Compare against Soil2Cover/SoilFlex or measured benchmark, not invented penalties |
| Weather | Local virtual seasons and rain may not equal actual weather | ADAPT; optional climate profiles and forecast uncertainty | Calibrate time units and wetness dynamics; do not import local real weather by default |
| Crops | Growth, maturity, yield, losses, moisture may be simplified | INTEGRATE PF; SHADOW rotation, water balance, harvest moisture where useful | Multi-season paired save experiments; compare published crop model reference |
| Nutrients | Discrete application/soil state vs actual nutrient cycles | INTEGRATE PF; optional nutrient ledger | Mass/area units; verify application rate, section coverage, no double effects |
| Tillage | Working depth, residue and compaction feedback may differ | ADAPT; SHADOW draft and operation quality; optional extension | Measured consumption and work width; crop/soil condition sensitivity |
| Loading | Fill triggers can abstract positioning, transfer rates and capacity | ADAPT; realistic approach and reservation; optional transfer-rate extension only if feasible | Measure activation, stock delta and time, moving unload and full-destination recovery |
| Economy | Fixed/virtual prices, contracts, costs and subsidies differ | ADAPT; separate game money from reference economics | Accounting invariants, price windows, no automatic transactions without policy |
| Animal welfare | Production mechanics not equivalent to biological needs | ADAPT; optional informed policy, not veterinary guidance | Validate feed/water/store quantities and supported operations |
| Forestry | Tree interactions and equipment differ from real hazardous work | ADAPT; game-only automation first | Separate capability graph; real scope deferred |
| Infrastructure | Free placement, collision meshes and triggers may not reflect building access | ADAPT; model approaches and clearance; invalidate map after edits | Placeable changes, blocked docks, steep access, door state |
| Traffic | NPC behavior differs from real traffic rules | ADAPT; conservative stop/yield; never claim real road readiness | Crossing traffic, player takeover, bottlenecks, signal changes |
| Perception | FS25 ground truth is privileged, unlike actual sensors | SHADOW sensor fault/noise model; separate simulated perception backend | GNSS loss, occlusion, localization bias; no ground-truth leakage in transfer tests |

## Agronomy model — research requirements

- Field management: crops and rotations, catch crops, planting/harvest windows, crop suitability, cultivar uncertainty, field ownership, slope, drainage, irrigation, water availability, soil texture, organic matter and nutrient state.
- Precision application: rate units (kg/ha vs L/ha), prescription maps, working widths, individual section footprints, overlap, no-spray buffers, calibration, machinery compatibility. PF 3.0 provides a meaningful base [S08].
- Soil: controlled traffic farming, tire pressures and axle loads, wheel pass count, moisture, compaction risk and fuel tradeoffs. Soil2Cover [S13] and Chrono [S18] are reference research, not drop-in agronomic truth. Start with transparent risk proxies and confidence labels; require measured calibration before absolute predictions.
- Harvest: crop-specific quality and timing, combine throughput, fill capacity, moisture, crop losses, processing and transport bottlenecks. Weather deadlines are uncertain. Forecast both fill time and unloading availability; schedule multiple carts together rather than nearest distance alone.
- Logistics: material stock/flow, density conversion only when known, incompatible materials, trailer capacity by volume/mass, throughput, silos, fuel, liquid transfer, pallets, bale handling, spoilage, storage and processing. Treat actual game outcomes as authoritative.
- Energy and maintenance: measured consumption and service state, availability windows, electric charging/refueling, operating hours, wear estimates, route and machine tradeoffs.
- Long-term planning: seasonal objectives, crop rotations, equipment acquisition, lease decisions, production dependencies, finance and resource constraints. User-set spending limits and approval policies.

## Mathematical structure

Use a constrained multi-objective model: minimize weighted normalized time, fuel, avoidable soil impact, crop damage, unproductive distance, waiting, financial cost and interventions. Safety, capability, legal and resource constraints are hard constraints, not soft weights. Separate monetary, physical and preference units. Show Pareto alternatives and uncertainty instead of declaring one universally best farming practice.

Possible calibrated proxies: wheel pass raster; effective field capacity = width × speed × field efficiency (with explicit units); estimated fill time = remaining capacity / observed inflow rate; slope/curvature dependent speed and swept geometry. These are model primitives; effective field capacity does not capture every crop or implement, and fill prediction must handle zero/variable rates. For physical safety do not rely on a simplistic speed formula alone.

## External agronomy candidates (not yet evaluated)

APSIM, DSSAT, WOFOST/PCSE, FAO AquaCrop, SoilFlex, Terranimo, weather/soil data providers and local extension-service best practices. Investigate open licenses, input requirements, climate/crop validity, runtime cost and ability to run reproducibly offline. Do not force a detailed crop model into FS25 if the game cannot expose useful inputs or outcomes.

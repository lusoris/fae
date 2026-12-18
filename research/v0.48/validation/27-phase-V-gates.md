# 27 — Phase V research gates and coverage

Cumulative extension of 17, 21 and 24. 18 canonical modules retained. Research not saturated; no code clone audit, game instance or biological field trials. Research and public documentary evidence do not certify game behavior. All earlier work packages and all 131 candidate operation IDs preserved. This phase deepens providers and gaps; does not inflate operation count with duplicate variants.

## P0 game-first gates

| ID | Requirement | Experiment / acceptance | Owner |
|---|---|---|---|
| V01 | Stable installed crop/material identities | Read-only census of vanilla + custom map + mod fruit/fill types; reorder mod load, restart, field split/merge; no wrong type or false patch history | M01/02/14 |
| V02 | Effective calendar and rates | Observe same production and crop stages at different configured days/month, game time acceleration, pause, reload; actual per-period rate reconciles; no biological double-step | M01/10/14 |
| V03 | Recipe capacity semantics | Compare one vs two enabled recipes, shared on/off, empty input/full output, partial cycles, costs, pallet queue and reload; model matches observed output or marks unsupported | M06/08/14 |
| V04 | Physical flow | Grain, mixed feed, pallet, timber, slurry, aquaculture and construction inputs; observed source, payload, transfer, destination and processing; no virtual stock mutation; reject inaccessible endpoint | M06/07/09/14 |
| V05 | Mod effect ownership | Base, PF, crop rotation variants, AFC, EAS, capacity, moisture and combinations from register; detect config changes and conflicts; FAE never adds second active effect | M12/14/18 |
| V06 | Player remains player | Choose job, manual delivery/mixing/harvest, break/deviation, handback, autonomous helpers; no double command, artificial mandatory work, lost progress or surprise transfer | M06/08/10/14 |
| V07 | Prediction and observed facts separated | Deliberately wrong yield or feed forecast; actual ledger unchanged; replan or show unavailable. No synthetic consumption, stock creation or unapproved economic action | M02/06/08/09 |
| V08 | Capacity and approvals | Hard stock, cash, time, machine, storage and access constraints; contradictory objectives yield explanation; no purchase/build/sell beyond approved policy | M06/07/08/09 |
| V09 | Output quality and batch basis | Mixed lots, partial unloading, drying, bales, decay, storage full, sale, reload; loss/water/volume basis explicit, mass balance where available; unknown otherwise | M01/06/14 |
| V10 | Mod and DLC compatibility | Read-only snapshot, inspect supported APIs, capability evidence per configuration. Unsupported mods/data use native or manual fallback. Test animal migration only on disposable save | M14/18 |

## P1 algorithmic gates

- Rotation/whole-farm optimization: exact small oracle and independent MILP/CP-SAT formulation. Test infeasible, missing feed, field history, perennials and window constraints, storage, physical hauling, player availability, purchases and timeouts. Evaluate plan stability, constraint satisfaction, expected and downside margin, inventory coverage, transport and service, no starvation or crop damage. Compare naive/crop-only, manually planned and joint optimizer with same available information. Do not compare on fictional baseline claims.
- Stochastic scenarios: scenario generation, seed, calibration, common random numbers, holdout years/maps, causal recourse, robust/minimax vs CVaR and expected objectives. Report risk/feasibility tradeoffs, no guarantee outside scenario set. Test disruptions, missing forecast, delayed player, storage breakdown. Use real observation only when acquired; current synthetic results not representative.
- Crop/soil forecast: compare native calendar and actual yields first; then simple empirical estimates vs AquaCrop/WOFOST/DSSAT on supported reference data, soil-water/nutrient mass and unit invariants, holdout crop/map/year, uncertainty. Keep shadow model optional and outside frame loop. No treatment recommendations or hidden growth modifications.
- Animal/forestry/aquaculture: compare native/custom consumption/production, age transitions, feed composition basis, fish batches and forest growth; preserve identity/permissions. Species-specific models, qualified external review, local validation required before physical use. Plant production and biogas recipe rates not physical safety model.
- Storage/process: exact mass arithmetic oracle, known conversion, unknown values and shared-capacity negative control; validate actual quality/stored quantities/energy/cost and deadlines. Check material custody through physical handling and native process receipts.
- Performance: capture long-horizon solve time, p50/p95/p99 frame and query latency, memory, scale map/fields/fleet/recipe count, repeated plan reuse; tune resource caps and caching by evidence. No game runtime results yet.

## Reuse and research disposition

| Family | Decision now | Gate before integration |
|---|---|---|
| FAO AquaCrop/OSPy, WOFOST/PCSE, DSSAT, APSIM | Research references, optional adapter candidates | Compare input support, version, model assumptions, accuracy and licenses (APSIM restrictions). No mandatory heavy dependencies |
| RothC | Shadow long-horizon C baseline | Verify applicable soil, inputs and redistribution terms; no extra nutrient effect |
| PF, two rotation mods, moisture and climate mods | Observe and integrate compatible active effect | Source/permission/runtime tests; one owner, do not copy mod without license |
| AFC/EAS/Dynamic Capacity/Animal Package | Observe effective rates and cohorts, no duplicate modifications | Settings and save migration, conflicts; not cosmetic assumption |
| Feedipedia, SoilGrids, MARS, machinery data | Reference data providers | Data rights, provenance and scale, no live internet requirement |
| 3-PG/FVS, fish model, ADM1 | Later optional research models | Domain datasets, applicability, model test, licensing, qualified review |
| Production managers and distribution mods | Forecast/UI comparison only, external transfers observed | Physical movement invariant, common custody/recipe graph |
| FarmDESIGN/IFSM and risk optimization | Reference research for M08, no second farm planner | Reproduce comparable cases; not automatic real-world advice |

## Screening record and remaining questions

Screened targeted public web queries and selected source docs on crop water balance, phenology, multi-model intercomparison, soil carbon, rotations, nutrient accounting, disease management, animal feed and capacity, forest growth, fish models, production sharing, storage drying, machinery cost and economic risk. Added S173–S206 (34 source entries), reused existing source IDs for matching families. Search engines may omit relevant publications and regional sources. Included official sources and primary or review articles where retrieved, used ModHub descriptions as author claims and public metadata for API evidence. Excluded unrelated old FS19/22 forum examples as current API evidence, repeated search aliases, commercial download descriptions without confirmed terms, and unsupported predictions. No full systematic screening protocol, bibliographic database export, field data download or paper reproduction. Actual API checks must use installed build. No quantitative meta-analysis effect sizes copied into presets.

Remaining in this domain: exhaustive installed crop/animal/fish/tree registry; perennial/tropical/plantation growth, protected cultivation, irrigation/drainage/flooded rice, soil erosion/compaction recovery, regional IPM thresholds, grazing/animal welfare and real nutrient chemistry, forestry assortment/harvest optimization, aquaculture system-specific models, cold chain and silage fermentation, industrial energy/cost/maintenance, financial scenario and storage sizing, measurement datasets and license assessment. Literature expansion by region and domain is still required. These remain providers within existing modules, not new engines.

Next major phase VI: geospatial intelligence and advanced routing — topology extraction, map updates, semantic lane graph, field/forest access and loading poses, multi-body swept envelopes, continuous-time reservation/deadlock prevention, hierarchical/incremental search, coverage geometry, multi-modal road/rail/water/air and map-editor/player guidance. Compare native/AD/CP and research libraries, exact small oracles, large-scale synthetic stress cases. Later phases AI, player/Studio, source-level clone audit and global standards/real-world interoperability, final plan. Do not conflate research phase done with implementation gate passed.

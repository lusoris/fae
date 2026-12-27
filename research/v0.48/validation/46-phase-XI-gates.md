# 46 — Phase XI validation and research gates

Scope: initial dedicated screen of G07, not closure. No implementation or benchmark in FS25. All gates below remain open unless explicitly marked synthetic reference passed. Establish actual game version, DLC, map/mod combinations, test save backups and user authorization before terrain edits. Use independent validation data and report failures.

| Gate | Evidence needed | Proposed acceptance rule |
|---|---|---|
| E01 runtime census | TerraFarm absent/present/version, config list, native construction and placeables | every applicable configuration classified observed / unsupported / untested; explicit fallback |
| E02 license | pinned license and author clarification, permitted adapters/redistribution | no copied or bundled modified TerraFarm; legal review before any combined release |
| E03 survey frame | native map coordinates, height quantization, no-data, heaps versus terrain | surveyed fixture known geometry; frame/unit mismatch rejected; report bias, error bound and resolution dependence |
| E04 quantity geometry | flat/sloped/zero-crossing/irregular regions, masks, independent mesh/raster integration | separate nonnegative cut/fill, convergent error, unknown coverage flagged |
| E05 dry mass and volume state | source/heap/bucket/truck/fill observation, fill-type yield, water | native quantities reconcile to observed conversion tolerances; shadow mass discrepancy visible, no minted inventory |
| E06 excavation and grading | stationary excavator, loader, dozer, trencher, compactor; tool config and work area | authorized normal machine inputs; verify partial/no-effect/overcut and grade; no movement shortcut |
| E07 protection | adjacent farm, buildings, terrain boundary, machine support, parked objects, moving human | no unauthorized edit in fixture; no assumption of real physical stability |
| E08 callback faults | preview, success, reject, duplicate, timeout, restart during edit | no duplicate custody, no blind re-execution, reconciliation before resume |
| E09 cache/coordination | temporary access, changed road/yard, blocked discharge, concurrent machinery | intersecting stale routes rejected, unrelated feasibility retained where evidence supports; reoptimize separately |
| E10 allocation | reference DP/brute force, LP/min-cost flow, MILP, larger typed scenarios | toy comparison passed 250 cases; scale/solver convergence and optimality gap still unmeasured |
| E11 transport and mining | physical trucks, weight/volume capacities, processing, waste and stockpile constraints | job traces show actual loading, moving, discharge and acceptance; zero unapproved virtual transfers |
| E12 construction stages | game-native project and placeable build, partial material delivery and completion | only observed accepted deliveries/stage advance; budget/approval respected; no invented payout |
| E13 player/MP | human drives, manual excavator, join/disconnect, conflicting mod controller | native control/permission preserved, scoped authority and resumable jobs, no stale commands |
| E14 resource costs | CPU/frame/server IO under edits, serialization, incremental map rebuild | compare to game and mod-only baseline; publish p50/p95/p99 and worst edit spikes, choose budget on measured hardware |
| E15 models and transfer | field datasets, geotechnical calibration, applicable standards full text | no certification claim; all hardware control remains disabled until separate governed program |

Reference `earthwork_oracle.py` uses homogeneous integer dry-mass quantities, 2x2 source/destination allocation, finite import/export capacity, forbidden edges, deterministic artificial cost. Row DP vs explicit 4-variable enumeration for 250 seeded scenarios, 99 infeasible in both. 7 feasible grade pairs under invented elevation options; each independently checked. Not an optimized industrial solver, not a proof for all instances and not a real design. Greedy vs global is intentionally simplified; no comparison to AutoDrive/CP or TerraFarm performance. Full scheduling (travel cycle, congestion, multi-material blending, stock, access construction, weather, crew) remains future work.

## Search log and further work

Targeted searches: TerraFarm configuration, GDN terrain and construction, official FS construction/aggregate mods, autonomous excavation and digging force, multiscale terrain simulation, open-pit dispatch and cut/fill scheduling, UAV survey/DEM uncertainty, IFC and earthmoving standards. Selected results screened through abstracts, catalogues, repository trees and source slices. No full systematic review or citation-network exhaustion. Expand S425's 71 studies and S388's bibliography; search ASCE, IEEE, TRID, geotechnical/geomatics literature in English, German and other languages; include negative results and experimental datasets, de-duplicate papers by DOI/versions and code by provenance. Evaluate actual licensing of dataset/code rather than article alone. Record corpus, inclusion/exclusion, access gaps and runtime evidence. Do not treat national guidance or artificial model numbers as universal parameters.

Next dedicated screen: G08 site and farmstead design, layout, roads, storage/facility sizing and access, drainage dependencies, building lifecycle, utility corridors, CAD/BIM, constructible project sequencing and cost. Revisit G05 manipulation and G23 geospatial with data, and G20/G22 processing and environmental impacts. G07 changes from shallow to substantial initial screen, not closed. Preserve all other tracks and earlier research. Final deduplication expressly deferred until further discovery, evidence and tradeoff review.

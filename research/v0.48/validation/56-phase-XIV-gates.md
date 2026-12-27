# 56 — Phase XIV validation gates and search continuation

Every gate open for runtime/field execution. Synthetic experiment establishes only a finite reference, not game or hardware validation. No final architecture freeze.

| Gate | Required evidence |
|---|---|
| MNT-01 native semantics | Exact build, operating time basis, repair/reset cost, damage changes, owner and permissions; observe native workshop before mutation. |
| MNT-02 provider compatibility | ADS, EVM, Advanced Maintenance, Realistic Vehicle Service, passive implement candidates; test individually then selected combinations, discover conflicting writers and read-only fallback. |
| MNT-03 licensing | Review ADS GPL obligations and per-file notices, EVM explicit restrictions, other mod licenses; no copied unlicensed source. |
| MNT-04 asset identity | Detach/reattach, changes of configuration, reload, ownership/lease and replacement; no collision or misattributed history. |
| MNT-05 time | Pause, accelerated game time, dedicated server/no player, service windows, clock jumps and save/reload; stochastic failure not FPS dependent. |
| MNT-06 fault handling | Actual critical fault invalidates only affected operation; no AI continuing prohibited work; unknown state abstention. |
| MNT-07 human authority | Manual takeover, workshop restrictions, shared control, disconnect, cancellation and requalification; no forced takeover. |
| MNT-08 physical recovery | Supported tow/low-loader/kit/delivery and actual physical receipts; no unauthorized reset or direct position change. |
| MNT-09 reservations | Correct bay size, shared access, part/tool/technician capacity, opening hours, overlapping jobs and cancellation. |
| MNT-10 billing | Native/mod quote expiry, recalculation, actual charge, rejection, duplicate receipt and missing response; no double debit. |
| MNT-11 spare parts | Correct compatibility, stock reservation, order lead time, actual receipt/return and quality; no double allocation or virtual receipt masquerading as physical. |
| MNT-12 prognostics | Grouped held-out assets, censoring/exposure, uncertainty calibration, distribution shift, comparison to simple age baseline and no future-label leakage. |
| MNT-13 scheduling | Same demand/initial condition, feasible constraints, exact tiny oracle, bigger scenario solver gap, rolling horizon, worst-case deadline and recovery. |
| MNT-14 economics | Repair/overhaul/lease/replacement comparison with approved prices, downtime and salvage; G12 remains open. |
| MNT-15 telemetry | VDT raw vs dashboard transformations, unavailable/stale vs healthy, sampling limits, CPU budgets, version checks. |
| MNT-16 real-world scope | Full standards, OEM documentation, qualified review and read-only initial interface; no FS25 proof of safe machinery. |
| MNT-17 utility/PV | Vertical east–west bifacial vs elevated/tracking vs no PV, crop-specific PAR, clearances and service access; no assumed yield. |
| MNT-18 scenario isolation | Explicit opt-in to injected failure, test copy only, deterministic replay and no model changing a live save unasked. |

## Executed finite reference

`python3 experiments/maintenance_oracle.py`. Two synthetic machines, six slots; age 0–4 or failed. Failure probability conditional on age (invented), work completion or lost unit, one service bay, one part per service/repair, max one order/slot delivered at next boundary. Future demands and cost penalties known; realized future random failures unknown. Exact finite dynamic programming and forward evaluation over state distribution. Fixed reactive and age heuristics order differently; both know only present demand and state; joint policy knows future *specified* deterministic demand and distribution, not realization. Thus improvement includes planning horizon as well as condition/parts integration. Independent exact rational exhaustive short-horizon solver with separately generated actions and failure bits: 48 seeded two-slot cases all matched, including unavailable bay and initial failed machine. All values and policies from machine-readable results. No claim this is a realistic failure process: service/repair perfect age restoration, independent failure, unit slot, no transport, fixed guaranteed lead time, no installation or cost for storage capacity, no risk aversion. Terminal failed-state penalty included; unmet work cost varies by slot. Lower expected cost does not guarantee less unmet work. Censoring example shows failure-only hazard estimate 3.33x the exposure-aware estimator, under a synthetic exponential model with independent right censoring. Conditional Weibull examples have invented parameters. No model fitted to game or actual asset.

## Search ledger and remaining depth

Searched GIANTS `Wearable`, `Motorized`, `Vehicle:getOperatingTime`, workshop, Attachables; ModHub maintenance/repair/service/winch/implement variants; ADS, EVM and VDT pinned trees and selected files; agricultural machinery prognostics and Weibull reliability; joint production/maintenance/spare-parts and replacement; NASA prognostics; ISO 17359/13381/55000 series; agrivoltaic bifacial spatial/temporal PAR. Read public HTML, catalogue and abstracts/selected source; not all full papers or source code. Reuse existing IDs rather than duplicate prior native and maintenance mod entries. Search next: ASABE and KTBL machine cost/reliability datasets, DLG and OEM service intervals, lubrication and filtration, tire/track/tool wear, forestry/industrial stationary machinery, maritime and drone maintenance, queueing/crew-routing and spare-part optimization (multi-echelon/repairable), road recovery and workshop permissions, physical simulation of recovery in FS, full ADS/EVM/VDT source tests, independent datasets and full-text screening. Trace citations from S395/S544/S547/S548 and log inclusion/exclusion and exact query/date. Do not conclude saturation from this pass.

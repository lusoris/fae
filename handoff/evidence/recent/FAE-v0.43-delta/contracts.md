# Proposed semantic contracts — phase-local, no new canonical modules

Use prior canonical IDs where possible. Structures are suggestions for merge review, not frozen Rust/Lua schema or IPC protocol. Each object carries schema version, source-world/profile, source revision, authorization scope and event or observation timestamp. Unknown is explicit; do not coerce to zero or a default safe status.

| Semantic object | Required distinctions and fields |
|---|---|
| MaterialLot | stable lot identity, material type, quantity/unit/basis, source, location, observed state, independent QA disposition, uncertainty |
| LotRelation | physical event ID, input/output IDs, type (split, mix, transform, repack), recorded quantity and conversion/loss basis, provenance; unknown segregation explicit |
| MaterialDisposition | lot, policy revision, held/released/withdrawn/unknown, actor, reason, evidence, time, supersession; not material quantity mutation |
| ThermalObservation | observed variable, air/product/core/location, unit, value, calibration, clock/observation/receipt time, uncertainty, source/profile; no use of simulation observations as live data |
| ThermalZone | capacity, envelope, ambient, air and product state, power and door state, compatible material constraints; model version and fidelity |
| ExposureForecast | lot, horizon, model domain/version, input validity and missingness, uncertainty, predicted quality (not authorization) |
| WorkDemand | task, physical machine/material, environment, ergonomic load evidence, aid/skill requirements, user preference, availability; no biometric inference |
| ServiceRequest | asset/component, observed symptom, affected operation, criticality/time window, parts, skills, location, status, authorization, prediction separated |
| ServiceResource | provider, skills, shift/availability, tools, parts, location, transport modes, capability evidence, custody/permissions |
| AssetLifecycleEvent | stable asset/component ID, acquisition/commission/use/inspect/repair/retrofit/retire/recover, config revision, verified effect, units and ledger refs |
| LifecycleScenario | service target, horizon, price/discount basis, alternative costs, energy/mass/emissions ledger refs, assumptions/uncertainty; never committed purchase |

Quality events may reference generic physical receipts without reapplying those effects. Real approval and native gameplay authority remain separate. No synthetic repair, material mutation or disclosure from prediction. A game scenario must never emit real recall or control messages.

## Merge order
1. Inspect actual canonical material genealogy/pedigree and asset modules. Map staged candidates to existing operation semantics, retaining source aliases and marking conflict/unknown. Do not renumber previous IDs.
2. Reuse existing time, units, energy, service scheduling, identity, permissions, receipts and provenance interfaces. Audit existing Rust crates and external dependencies before promoting a design; no additional repo or package assigned here.
3. Add only non-overlapping requirements and gates after comparing existing 767 acceptance entries; cross-reference prior gates rather than duplicate.
4. Execute runtime evidence gates on approved FS25 build/disposable save; real-world norms/data validation separate. Synthetic tests only validate these reference algorithms.

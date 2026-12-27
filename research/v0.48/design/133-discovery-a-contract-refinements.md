# Phase XXXIX — overlay contract refinements

Status: proposed constraints, no implementation or production acceptance. These refine existing M01/M02/M06/M09/M10/M12/M14/M16 responsibilities, not new canonical modules. See [discovery pass A](../registers/discovery-pass-a.json).

| Contract area | Additional information | Boundary |
|---|---|---|
| Material conditioning | Native fill identity, provider and revision, conditioning operation, wet/dry basis if measured, output and byproducts, energy/utility inputs, spatial strata, observation timestamps | Native volume is not wet mass; ideal water removal is an independent model, not native state mutation |
| Quality evidence | Assertion ID, property/units, sample ID, source lot generation, scope, sampling method, observation/analysis time, custody, uncertainty, qualified report and transfer rules | A grade decision, quality measurement, sample and sale are distinct; unknown is not cleared |
| Herd state | Native husbandry/cohort identity and authoritative count, independently observed member IDs, presentation location, physical custody/movement receipt | No inference of feeding, reproduction, occupancy or animal transfer from rendering |
| Authority | Farm-scoped native presence signal and revision, policy/provider identity, current command lease, disconnect/reconnect generation, uncertain/pending state | Permission to queue is not permission to commit; no synthetic activity or bypass |
| External maintenance | Reviewed site proposal, applicable authority, external permit scope and validity, independent isolation and occupancy evidence | No real actuation, no permit issuance by FAE, no automatic restart or claim of safe physical work |

Numerical reference: [script](../experiments/discovery_a_quality_oracle.py) and [results](../experiments/discovery-a-quality-results.json). It verifies a simplified exact balance, local-vs-average constraint and deliberately strict scope predicate. It does not model actual drying rates, heating, material quality or safety. A native or real validation gate requires distinct evidence. Historical acceptance index and controller handoff remain immutable v0.38 snapshots; the additive overlay carries the proposed routes, gates and evidence digest for later scoped review. No package closed or queued.

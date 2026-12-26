# 148 — Hazard, exposure, incident and settlement refinement

Additive review overlay; retain existing M01–M18 ownership, K01–K20 facets and P00–P17 packages. No production API or admitted operation. All effects remain provider-scoped; real-world output is proposal/review only.

| Record | Required fields and semantics | Primary review facet |
|---|---|---|
| Hazard scenario | domain, source/version, world/member, hazard type and parameters, issued/valid time, coordinate reference, spatial support, calibration and uncertainty | K13/K17 |
| Hazard extent | alert vs observed vs inferred vs simulated; revision, references, effective interval, geometry/coverage/uncertainty; unknown and not-applicable distinct | K02/K13 |
| Exposure evaluation | asset, configuration and footprint, whole occupied interval, relevant hazards and limits with evidence, validity and affected revisions; not physical clearance | K04/K11 |
| Native event setting | game build, save, effect owner, enabled/visual-only/disabled, exact affected entities and observed native effects; shadow read-only unless explicitly supported and authorized | K16 |
| Incident | stable incident and epoch, affected scope, separate alert references, service requirements and independent task/resource/authority state | K06/K12 |
| Restoration review | exact asset and incident, state revision, required independent observations, reviewer scope, result and uncertainty; review is not control authority | K11 |
| Loss estimate | physical stock/flow quantity, units, cause and period, baseline/version, uncertainty, valuation basis, overlap tags; financial settlement distinct | K07/K08/K13 |
| Insurance or assistance obligation | exact fictional/native or independently reviewed policy, scope, edition, insured object/index, trigger and evidence, claim and approval identity; no real submission | K08/K18 |
| Settlement receipt | immutable stable identity, source, claim, amount, currency, status and revision, provenance and reconciliation; duplicates are not further payments | K08/K12 |

## Invariants

- Separate current observation, issued warning, forecast, and simulated scenario. Preserve joint member/world identity and do not default to independence. Data gaps remain unknown. A warning is not proof of damage, and warning expiry or cancellation does not prove restoration.
- A route proposal references full occupied intervals and geometry, including waits; unknown availability does not imply clear access. Native physical controls and manual authority remain separate. A toy time-expanded path is not a road-safety determination.
- One native effect owner; respect disaster/realism settings and preserve observed damage receipts. No artificial inventory, wear, crop, or monetary changes from an advisory shadow model.
- Asset restoration, incident status, task lifecycle, reservations and control leases reconcile separately. Actual emergency services and real-world physical authority remain outside the game adapter. Preserve user choice and provider rules; never issue an actual emergency command.
- Financial loss is not payout; policy triggers and eligibility are contract-specific. No forecast or claim auto-posts cash. Duplicate or conflicting receipts must not create extra effects; conflicts require independent adjudication. Loss estimates retain counterfactual and non-overlapping accounting boundaries.
- Use existing planner, simulation, spatial index, validation and settlement contracts. Reuse research from G38/G39; no new global hazard engine or dependency. Consult the open gates, and do not interpret reference success as qualification.

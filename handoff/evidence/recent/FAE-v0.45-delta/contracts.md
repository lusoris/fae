# Proposed contract refinements — XLV

Provisional overlay, match against existing canonical contracts and repository code. Preserve existing IDs. Do not instantiate a second material, operation, or resource engine.

| Record | Candidate fields and invariants |
|---|---|
| CompositionObservation | Lot/sample ID, constituent identity/species, quantity and basis (wet/dry/volume), method, detection/quantification limits, uncertainty, sample time, represented scope, lab/provider, revision. Unknown, censored, measured and predicted distinct. |
| ComponentPartition | Input/output material IDs, measured or modeled disjoint component vector, process revision, stream fractions, retained stock, residue, emissions, uncertainty. Compatible dimensional basis; no sum of overlapping total and species. |
| ProcessCapability | Native provider/recipe vs physical shadow model, accepted types, rated and effective capacity, input range, utility requirements, waste/reject capacity, downtime, legal/authority restrictions, evidence and revision. |
| MaterialEligibility | Lot or cohort, intended use, jurisdiction/version, qualified authority, underlying sample refs, validity interval, conditions, verdict (approved/denied/unknown/expired), revocation. No release by planner. |
| QualityPort | Source/consumer role, compatible predicates, physical port, pressure/flow or handling limits, grade provenance, segregated capacity, permitted edges; absence of quality evidence means unavailable for quality-sensitive operation. |
| QualityFlowReceipt | Actual quantity and basis, source/destination compartment, physical witness, accepted quality and authorization, partial/rejected amounts, idempotency, time; no inferred transfer from reservation. |
| NutrientDemand | Field/zone, period, separate component form/basis, demand and cap, uncertainties, existing soil/management state and evidence. No hardcoded universal limits. |
| MaterialGrade | Origin, classification standard/version where applicable, sampling methods, wet/dry/ash/LHV/HHV basis, interval and acceptance evidence; grade is not fill type. |
| ExchangeOffer | Actor, lot/flow or utility, availability time series, quantity, compatibility and quality, route/access, terms, dependency, reservation, cancellation, authority; no stock or money effect on proposal. |
| MaterialPassport | Durable identifier, model/batch/item or cohort scope, composition/grade refs, transformation ancestry, issuer, correction/revocation history, selective access, version and integrity; not certification by existence. |
| AttributeClaim | Claim model, defined boundary and period, characteristic/quantity, issuer, evidence, transfer/retirement/revocation history; no phantom physical stock, no duplicated allocation. |
| BoundaryMetric | Functional unit, boundary and horizon, reference scenario, gross recovery, net displacement, costs/energy/emissions/quality and uncertainty; no unqualified sum across units. |

## Ownership and failure semantics

Existing task lifecycle applies. Planning and forecasts never commit effects. Native/authorized provider owns actual conversion, transfer or field effect; optional physics layer is read-only unless a separately validated gameplay provider explicitly owns that effect. A quality/permission veto is hard. `observed → classified → independently approved → reserved → physically transferred → observed receipt/reconciled`. Unknown/expired/revoked records restrict eligible destinations; controlled hold, escalation and authorized recovery are explicit. Player/manual activity reconciled, not silently rolled back. Game native and SI shadow quantity mappings are versioned and may be absent. Partial completion and residual handling are first-class. Store legal/evidence version, geography and effective dates separately from simulation time; no application of regional policy to base game by default.

## Candidate optimization abstraction

Use eligible arcs only; components and capacity constraints apply per lot/process/period/scenario. Whole network closure includes storage and losses; internal transfers cancel when aggregation boundary encompasses both endpoints. Nonanticipative reservations, uncertain component bounds, independent quality releases, explicit deficits and terminal stock. Compare exact small references and independent MILP/flow models, only select runtime methods after actual measurements and reuse audit. Physical receipts remain authoritative independent of predicted optimality. No real device control.

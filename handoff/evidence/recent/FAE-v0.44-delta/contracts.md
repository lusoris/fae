# Proposed semantic refinements — Phase XLIV

Not a protocol version, API commitment or implementation. Match against existing contracts first.

| Record | Minimum candidate fields and invariants |
|---|---|
| MarketObservation | Source/provider, revision, material/grade, quote type (index/indicative/offer/executed), unit/currency/tax/quantity basis, market stage, event/publish/receive time, validity, confidence and license. Unknown != zero. |
| OrderCommitment | Actor scope, buyer/seller, authorized offer, requested/reserved/fulfilled quantities, quality and destination, delivery window, terms, cancellation and settlement reference. No stock or money mutation on proposal. |
| DeliveryReceipt | Physical transfer evidence, requested vs accepted quantity and type, source/destination custody, conversion, rejection/partial completion, native settlement and idempotency key. Preserve genealogy. |
| Dependency | Service/asset/link, upstream dependency ID, common risk group, AND/OR/threshold semantics, time-indexed capacity, availability, evidence and unknown state. No assumed independence. |
| ContinuityScenario | Isolated baseline and affected dependency, capacity/time/uncertainty, policy and scenario provenance, restoration and unmet service; never commits world state. |
| ReserveCommitment | Approved alternative source, validated independent access/capacity, quantity, valid time, contract cost, exercise conditions, owner and actual fulfillment receipt. Reservation != delivery. |
| CarrierRecord | Type/instance/cohort resolution, tare, dimensions, nesting, owner/pool, custody, status, location, load membership, compatible use, inspection evidence, repair and loss record. Deposit separate. |
| CarrierTransition | Event ID, prior and resulting state, physical witness, actors, actual quantity/identity, cleaning/inspection provider result, timestamps and reconciliation. No inference of usable status from elapsed time. |
| SurplusDisposition | Lot, physical quantity/basis, stage, quality and eligibility evidence, permitted destination classes, capacity/acceptance, approval, actual transformation/transfer, residual and provenance. Unknown remains held. |
| OutcomeMetrics | Service/shortage units, denominator, demand horizon, scenario weights, cost basis, waste stage/destination, emissions boundaries and uncertainty. Never combine dimensions without explicit utility policy. |

## Authority and effect ownership

`propose → verify capabilities and eligible state → approve/claim/reserve → recheck → execute native/authorized operation → observe actual effects → reconcile/settle → close/partial/replan`. Preserve the existing task identity across manual, assisted and autonomous work. No planner-side stock edit, payment, release, health classification or direct actuator call. A sale provider may own a money effect without owning transport. No two providers mutate the same stock/output effect. Observational/shadow evaluation never alters game economy or real external services. Cancellation is not an implicit financial refund or lost cargo; query actual provider evidence.

## Core optimization form (research candidate)

For lots l, destinations d, periods t, scenarios s, a candidate decision x[l,d,t,s] is bounded by physical lot supply, destination eligibility, actual transport, capacity and time. First-stage reservations are nonanticipative; only eligible exercised reserve becomes fulfillment. Demand balance includes unmet demand, partial fulfillment and backlog explicitly. Hard safety/quality/permission constraints cannot be relaxed by penalty. Compare multiobjective Pareto trade-offs and exact small oracle before large heuristics. Evaluate state uncertainty and forecast lag. Do not require a particular solver or crate until reuse audit.

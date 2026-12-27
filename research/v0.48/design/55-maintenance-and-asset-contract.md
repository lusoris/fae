# 55 — Maintenance and asset contract (provisional)

Normative **proposal** for future FAE code, not implemented API. Integrates 20, 23, 26, 32, 41, 45, 48 and 52. Keep logical owners provisional and preserve all earlier capability requirements. No new separate maintenance scheduler needed as a starting hypothesis; final architecture not frozen.

## Typed state

- AssetKey: world/save epoch + stable backend ID + generation; optional persistent linkage approved by backend. AssetAssembly: configuration revision, child assets/components, attachment relationships and allowed capabilities. Distinct property owner, lease, service billing authority, operator and control lease. Never use node IDs as durable identities.
- Observation: asset/component, provider/version, observed_at (simulation clock + monotonic receipt; UTC optional), age basis/unit, measurement value, quality, observed/derived/estimated/shadow kind, valid_until. Missing, not supported, temporarily unavailable, stale and unknown are explicit variants. Unit conversion and dashboard rounding documented; raw data never reconstructed from rounded display without error bounds.
- HealthState: actual native/mod state (reported), capability availability by required operation, fault evidence, estimated future risk. No single numeric "health" field substitutes for those. Failure cause may be unknown. `READY` only if required capability and permissions are observed and valid.
- ServiceRecipe: supported provider, scope, affected capabilities, eligible place/tools/parts/operator, required downtime, quoted price, expiry, currency, duration and clock basis, expected postconditions, permitted automation mode, effect owner, abstract/physical classification. Recipe cannot assert actual part use without source. Real backend starts observe-only.
- ServiceIntent: idempotency key, requested scope, asset and config revisions, fault/condition evidence, operation plan, reserved bay/parts/time/tool/technician, exact quote bounds/expiry, owner approval reference, requested action, authority epoch. Price is recalculated by authoritative backend; mismatch requires policy check or fresh approval. No arbitrary price override. All commands validated on server. The model never issues direct calls.
- ServiceReceipt: actual outcome, provider transaction ID if exposed, event time, observed before/after capability/damage, consumed materials, debit references, asset/config revision, physical custody, uncertainty, status. Distinguish successful service from machine fit for every task. Use reconciliation, not blind retry if response missing.
- WorkAvailability: operation-specific feasibility (ready, restricted, service reserved, in service, faulted, isolated/recovery pending, unknown). Separate predicted availability and actual state. Never treat an overdue but functioning machine as broken unless provider policy says so; never treat forbidden motion as permissible because schedule is urgent.

## Lifecycle

Observe -> diagnose/abstain -> propose maintenance/repair or recovery -> authorized reservations -> travel/physical delivery -> service admission -> execute supported native action/manual step -> observe effect and charges -> verify needed capability -> release bay/parts/authority -> resume or replan. Failed, canceled or partially completed operations reconcile location, material, cost and restrictions before releasing resources. Persist event log and pending references; reconstruct after restart using actual game state, not merely previous plan. No hidden damage writes or resetting to restore a demo. Manual takeover can request cancellation only when the active provider permits it; repair lock is not bypassed. Fault invalidates dependent trajectory/operation leases as appropriate, but unaffected human work remains possible. Stationary plants and utilities use same lifecycle.

## Single effect authority and compatibility

| Effect | Potential writers | Policy |
|---|---|---|
| Damage/condition | native, ADS, EVM, Advanced Maintenance, custom | Discover active owner by capability and effect; fail closed if contradictory; observation-only when ambiguous. |
| Wear/duty | native hour meter, engine mods, custom | Different clocks legitimate; one writer per actual field; preserve calibration basis. |
| Fault generation | ADS/EVM/native/extension | No double draws or duplicated hazards; simulation provider owns faults, estimator predicts only. |
| Service transaction | native workshop/mod/service provider | One charge and one recipe execution; no duplicate FAE debit; reconcile partial actions. |
| Battery/thermal state | utility/physics/maintenance mods | Discover per component and unit; distinguish simulated starter battery from traction battery. |
| Recovery/position | native reset, recovery mod, physical tow | Explicit execution class; no silent teleport. |
| Part inventory | provider, warehouse ledger | Observe actual parts where present; no synthetic stock treated as native. |
| Operating authority | human, GIANTS, AD/CP, FAE, workshop lock | Per-channel fence; service restriction respected; no competing writer. |

Standard preset observes native wear/repair and permitted native services. Enhanced adds planning, job board, workshop reservations and forecasting, no extra wear by default. Realistic integrates compatible installed maintenance provider, physical tool/part movement where possible, optional calibrated shadow or extension only with explicit consent. Research uses synthetic stochastic fault injection only in designated disposable scenario, never silently changes live saves; real hardware read-only. No mandatory online service or LLM. Controller, telemetry and UI share existing canonical interfaces, not separate schedulers or ledgers.

## Suggested ownership (subject to final dedupe)

`contracts`: units, schema, clocks; `world`: asset observation mirror and IDs; `operations`: service/custody lifecycle; `coordination`: bay and access reservations; `planning`: service/fleet/resource scheduling and economics; `estimation`: diagnostic/prognostic model families; `validation`: capability/permission checks; `runtime`: epoch, retry, journal, provider conflict detection; `fs25`: native provider adapter and permission-scoped effects; `sim`: scenario generator; `studio`: presentation; `lab`: tests, benchmarks and evidence. A domain-provider pack can contribute wear/parts models; no assumption `agronomy` owns all asset models. All names provisional.

## Integration requirements

Probe from read-only mode; list installed provider versions, license and exposed capabilities; validate raw vs derived values; inspect exact service command interface; negotiate read/action scope; fixtures under copied saves; confirm whether authoritative server can invoke documented method with legitimate user/farm context. Never send spoofed network events or bypass native control restrictions. Unknown/unsupported operations remain manual. UI shows why operation unavailable, quotes/risk intervals with source, proposed work, alternative job, and return-to-service evidence. Optional mobile service businesses and recovery work are ordinary claimable jobs. Actual vehicle, infrastructure, spare-parts and labor support remains discovery-dependent.

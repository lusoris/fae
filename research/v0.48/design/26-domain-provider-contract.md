# 26 — Domain providers and hierarchical whole-system planning

Status: normative proposed FAE interfaces; no FS25 implementation. Refines M01/02/06/07/08/09/10/11/12/14/15/18 of design/12. No additional canonical module or separate planner. Retain 20 operation/authority and 23 machine-calibration contracts. Preserve offline, modular, free access, physical custody, native play, creator observation and research-only real-world backend.

## 1. Three separated layers of truth

`ObservedState` is the actual backend snapshot/events, timestamped with engine build, map, profile, mod/config digests and quality. Observations of external transfers, game biological outcomes, actual player operations, purchases and prices are never overwritten by forecasts. `ModelState` is independently versioned, shadow forecasts and distributions; calibrated predictions can support planning but are not transactions. `EffectOwner` is the selected legitimate in-game mechanism allowed to apply one effect. Native rules or a compatible installed mod normally owns game effects; optional FAE extension must explicitly acquire ownership with opt-in and conflict checks. Enabling Research preset never by itself switches effect owners or upgrades verified capabilities. Real world has separate authoritative measurements/permissions; no hidden game facts there.

Model providers are pure deterministic given explicit state and inputs or receive a versioned seed/scenario. They report validity interval, required observations and missing data, unit/basis, applicable species/material/topology and scale, outputs/uncertainty, capacity/cost and constraint descriptors, and optional proposed operation graph. Read-only forecasts are supported without autonomy or native service where feasible; no model provider directly actuates, changes balances or books money. M08 has one goal and solver interface; M06 has one execution/receipt state machine, M07 one reservation registry, M09 independent validator. M10 commits approved operations; M14 enforces game authority and explicit player input. External model programs can run as research tools M18 without shipping as runtime dependencies.

## 2. Suggested data contracts (not production serialization)

```
Observation { entity, property, value, unit, basis, source, confidence,
              game_clock, physical_clock, calendar_revision, world_revision,
              config_revision, sample_support, missing_reason? }
ProviderDescriptor { id, version, input_schema, output_schema, source_ids,
                     domain, fidelity, applicable, clock_basis, licence_status,
                     resource_budget, deterministic, checkpoint_version }
Forecast { state_revision, scenario_id, horizon, assumption_set, distribution,
           constraints, cost_components, limitations, valid_until }
EffectClaim { semantic_effect_id, entity_scope, owner, mode, version,
              settings_digest, observed_evidence, conflicting_claims }
PlanAlternative { plan_id, objectives_and_units, risk, hard_constraints,
                  forecast_revision, operation_graph, solver_status, gap?,
                  estimated_resources, approval_requirements, explanation }
```

Explicit property basis matters: wet kg vs dry kg vs volume; crop potential yield vs realized harvest; N mass vs game fertilizer stage; density uncertainty; animal count vs pallet count; in-game period vs actual minute. No default conversion across namespaces. `Unknown` is not zero. Negative and unavailable storage, nonphysical density, missing weather/phenology, and out-of-applicability model calls become validation results, not silently substituted data. Spatial supports (tree, plot, grid, soil depth, catchment, whole farm) and time supports (sample instant, interval, season aggregate) are preserved. Versioned changes invalidate downstream forecast, not physical observed state. Stable IDs from M01; backend dynamic identities mapped at runtime.

## 3. Hierarchy and decomposition

- Strategic horizon: configurable several seasons/years; choose rotations, fleet/storage/land/enterprise and production mix. Proposal only; no land purchases, building changes, debt or livestock sales without policy and approval. Multiple feasible alternatives rather than a forced optimal answer.
- Tactical horizon: actual calendar and inventory, harvest/treatment/maintenance windows, feed delivery and material processing forecasts. Link field/forest/animal/industrial activities into operation DAG with precedence, duration intervals, release time, deadline, demand/resource quantities. Include player-selected roles and job reservations as hard constraints. Temporal tasks must be feasible under availability and measured clock relation.
- Operational horizon: rolling assignments, paths and reservations, storage and handling capacity, human claims, partial work, actual prices and demand. Freeze completed/committed tasks; invalidate plans for meaningful new observations. Fallback: continue independently verified near-term work, hold or manual mode when uncertainty/bridge loss makes plan invalid. Never create inventory to rescue infeasibility.
- Execution: physical transport and actual manipulation in M06/14; every job has origin, destination or work footprint, actual machine capability, verified preconditions and observed completion. Internal transformations explicit; offsite goods use supported physical movement. No virtual distribution by FAE; external native shortcut changes tagged with origin and warning. No fabricated work for missing action.

Decompose by slower/faster horizons or domain scenario only when common capacity constraints are reconciled. Candidate methods: exact enumeration for tiny fixtures, dynamic programming for isolated rotations, MILP/CP-SAT for discrete allocation, LP for continuous valid constraints, rolling horizon and scenario sampling for uncertainty, column generation if scaled rotation problem requires, epsilon-constraint or Pareto frontier for user priorities. Nonanticipativity: scenario paths with identical observed history must make identical decisions before information differs. Do not use future hidden game state to tune current action. Benchmark timeouts, optimality certificates, resource caps and solution quality; a solver returning an incumbent is not proof of optimum. Human participation cannot be treated as an optional cost to eliminate: job choice and manual ownership hard constraints, show voluntary availability and workload only if player wants.

## 4. Process, storage and economic ownership

A recipe defines inputs/outputs, identity, accepted units, service time, shared resources, cost, capacity and transformation rule. Plant stock observations/receipts M06; demand and predicted yields M08; loading space and bay occupancy M07. `recipe_group` models shared capacity, not independent rates. Exact game sharing between enabled vs runnable recipes requires runtime verification (S109). Each receipt uses observed accepted quantities, optional quality or conversion, origin and IDs; if interrupted, reconcile rather than retry blind. Production output that becomes pallet/object takes physical storage volume and requires loading geometry. Unknown grade follows actual game semantics, not invented values. Preserve material dry mass and water separately when meaningful; volume conversion uncertainty visible. Account externally caused losses and direct sale with distinct events; no fictitious transport.

Money: game bank/transaction source is authoritative, forecast cashflow derived. Distinguish cash vs accounting expense vs imputed shadow costs vs environmental indicators. Do not debit depreciation, nutrient loss or energy twice. Proposed transactions with approval caps and price expiry; actual transaction is verified by change receipt. Loans, rents, taxes, subsidies and market behavior only as actually supported in game or explicitly shadow in research. No real financial advice or hidden trading strategy. User policy defines objective priorities and feasibility, no irreversible activity without approval.

## 5. Presets and conflicts

Standard = native observed constraints, native recipes, native time. Enhanced = more forecasts and optimization, no automatic changes to biology. Realistic = selected compatible optional effect extensions, configurable physical/agronomic constraints and shadow models; existing game mechanics respected. Research = controlled scenarios/seed and optional higher fidelity external provider, uncertainty/faults; never enable hardware. Custom = explicit selections of the above. All presets keep transport physical and player authority. No effect is forced by category label. All presets show which model/effect is active and why; record exact effective configuration and support in save sidecar. If conflict detected, block new FAE effect; leave existing user mods/settings unchanged, explain and request explicit resolution. Unknown or uninspectable third-party rules result in observe-only/fallback, not overwrite. No patching other mods' source without permission. Realism mods can be loaded independently. A missing paid DLC is a capability gap, not a reason to require purchase or copy its assets.

## 6. Acceptance and provenance

Each provider has unit tests and independent baseline/observed validation, calibration and held-out cases, license/data rights, CPU/latency budgets and version rollback. Model changes do not alter actual save data without migration consent. Scenario forecasts and benchmark results explicitly synthetic vs FS observed vs field observed; no cross-domain accuracy claim. All observation/mutation tests use authorized disposable saves; compare native and mod combinations with fixed map/build and no extra uncontrolled change. Required runtime tests listed in 27. Domain pack adoption does not count as more canonical modules. A single actor/resource/field ledger is shared across forestry, fisheries, factories, construction, vehicles, farms, emergency missions, service and future game content. No restriction to farm crops in internal data model.

# Municipal service and play boundary (candidate)

Extends 20/26/29/35/45/48/52/55/58/62/65; no new canonical module. Invariants remain proposals until authorized runtime tests. Distinguish capabilities from grants; provider effects from FAE intent; simulator from real operation.

## Demand and job

`ServiceDemand` has stable id and revision, world/save/farm/provider identity, service kind, directed segment/lane/side or area geometry and frame, target effect, time/validity interval, applicable weather/event generation, material and capacity units, owner/contract authority, admissible actor/tool/capability, protected regions, service and traversal constraints, desired postcondition, observation source and confidence. A `ServicePlan` references demand revisions, exact permitted provider, route with distinct transit/service steps, resource allocations, depot/stock reservations, dependencies, optional human roles, and expiry. No service simply because a route crosses a segment. Explicit unsupported and unknown states are valid.

`ServiceStep` includes scope/expected versions, traversal direction, swath or work object, physical action id, requested quantity, stop/recovery conditions. Runtime executor observes actual progress and returns `partial`, `complete`, `blocked`, `cancelled`, `unknown` or `failed`; coverage and settlement read observed evidence, not planned travel. Use idempotent `(demand_revision, provider_effect, operation_id)` receipt identity plus independent native transaction reconciliation; unknown effect outcome blocks replay. No fake reward, mission progress, asset edit or side effect. Weather can invalidate freshness, not retroactively invalidate a confirmed receipt. Repeated service must be new authorized scope, not duplicate money.

## Authority and roles

Provider capability discovered != grant. A mod permitting mowing/pickup on unowned land is not enough. Validate map/farm authority, explicit contract or permission, action channel lease, human opt-in, protected masks, ownership and native mission constraints. Observe native effect owners: weather/snow, surface, vegetation, inventory, mission, money, road graph, gameplay unlock. When competing writers or no trustworthy observation: refuse automated mutation or shadow-plan only. Select one mode per effect (native/mod integration, optional extension, shadow, unsupported); do not bypass native protections. Player takes control through existing lease handoff and sees job progress; mixed actor execution uses same intent. Disabling automation does not disable native play.

## Physical consistency

Service must expose whether it displaces, collects, compacts, transforms or discards material; no conversion between game liters, measured mass and energy without explicit mapping. Distinguish snow and water mass from volume, inventory lots, transport/containment and destination capacity. Salt/chemical effects only in a supported selected provider; otherwise explicit shadow model; no invented physical changes or universal real treatment thresholds. Observe road state and friction if supported; uncertain state changes travel feasibility and forecast uncertainty. Never use game treatment optimization to guide real hazardous road work.

## Event and preemption

Event report -> proposal -> authorized game mission/assignment -> resource claim -> confirmed handover -> physical execution -> provider-observed completion -> reconciliation -> release. Preemption is requested, never assumed. A human may continue the current job; if a carried object, implement, pending effect, route occupancy or native task has unknown state, wait for reconciliation or select another actor. Roleplay/emergency events strictly game-only; no real-world actuator, emergency call, actual dispatch or training claims. Do not override player camera, input or native mission choice. No auto-completion, hidden event generation, resource/achievement manipulation or telemetry disclosure.

## Intentional non-work

Default leisure/creative/exploration/collectibles modes are non-autonomous, not resource jobs. Opt-in guidance can show only player-selected destinations and disclosed information; do not reveal secrets, collectible locations or narrative outcomes unless explicitly requested and supported. Native free-play activity remains available without optimization, quotas or job prompts; optional UI filters and pause modes. Decorative/build changes use existing preview and approval contracts, with destructive actions separately authorized. Horse riding, fishing and crew roles preserve native controls. A real-farm scenario branch may model infrastructure proposals but never assert the simulation is an official engineering or emergency plan.

## Reuse and failure

M03/M04/M05 for geometry/route/coverage; M06/M07/M08/M09/M10 for jobs/occupancy/planning/validation/journal; M11/M12 for inferred models; M14 for adapters; M15/M16 for real transfer boundary; M17/M18 for player projection/experiments. Retain G38 intake ordering; no new repository or mandatory dependency. Test actual supported versions and no-mod fallback. On stale graph, missing provider, conflicting writer, insufficient capacity, lost lease or disconnected actor: no speculative success, preserve observed receipts, release safely scoped reservations, replan or defer. Independent reference check is not a production implementation.

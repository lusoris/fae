# 32 — Prediction, demonstration and assistant contract

Refinement of canonical M01–M18 ownership (12), authority (20), adaptive calibration (23), domain effects (26) and route lineage (29). Proposed interfaces only. No new logical module. All autonomous operations remain physical; users may manually drive at any time. Real-world actuation is not part of this contract's FS25 implementation.

## 1. Shared interfaces and authority

| Interface | Producer / consumer | Invariant |
|---|---|---|
| FeatureSnapshot | M02/M11; consumed by predictor | Immutable typed values with unit, source, timestamp, validity, configuration fingerprint, backend, world/operation/reservation revisions; no future outcome data. |
| PredictionReceipt | M11 → M08 | Quantity/horizon, point and interval or unknown, method, evidence scope, unit, input hash/revision, model/calibration IDs, validity deadline; never an observed fact or actuator limit. |
| ModelArtifact | M18 → M11/M13 | Hash, format, model/feature/schema versions, training provenance, data splits, domain, metrics, license, review state, resource limits. No implicit promotion or executable extensions. |
| DemoTrace | M14/M10 → M11/M18 | Opt-in, bounded event stream, causal observations and operator attribution without identity export by default. |
| OperationTemplate | M11/M18 → M06/M04/M09 | Parameterized capabilities, frames, stages, verified effects, preconditions, supported configurations, evidence and failure policy; not raw action replay. |
| GoalProposal | M13 or UI → M08/M09 | Typed operation goal, entity IDs, policy constraints, requested mode, request/epoch/revision, evidence; no authority grants inside model payload. |
| ValidationReceipt | M09 → M10 | Independent semantics, current geometry/permissions/material state; rejected reasons; does not confer permanent authority. |

The authoritative world remains M02, observed from M14. M11 cannot change facts, leases, inventories, reservations, map topology or effect settings. M13 has only scoped read tools and proposal tools; it cannot authorize, commit, purchase, sell, modify files, execute Lua, run shell, expand toolset or access arbitrary network endpoints. M08 consumes proposals as it would user/UI objectives. M09 validates and M10 issues fresh permission-bound operation commands via M14 only. Studio is read-only with a separately budgeted rendering/commentary path. No learned prediction replaces geometric validation, native control, or human override.

## 2. Prediction contract

Schema concepts (not a second schema library):

```json
{
  "kind": "duration_forecast",
  "quantity": "travel_duration",
  "unit": "s",
  "clock_domain": "simulation_elapsed",
  "estimate": 145.0,
  "upper": 162.0,
  "interval_semantics": "episode_marginal_upper",
  "target_coverage": 0.90,
  "calibration_group_count": 100,
  "model_id": "example-not-deployed",
  "calibration_id": "example-not-deployed",
  "scope_id": "example-config-scope",
  "snapshot_revision": 42,
  "reservation_revision": 7,
  "valid_until_tick": 5100,
  "status": "illustrative"
}
```

A prediction identifies the exact target (time until service vs elapsed transport vs finish time), basis (volume/mass/count, simulated or wall time), the applicable context and whether an interval is marginal, group simultaneous, heuristic or uncalibrated. Do not imply a guaranteed per-case probability. Unknown, unsupported, stale, censored and unbounded are explicit tagged states, not numbers 0, NaN or Infinity in JSON. Use physical-domain ranges only if grounded; avoid arbitrary clipping that creates falsely narrow bounds. Expired forecast is a cache miss, not a reason to freeze gameplay. A newly released storage reservation, traffic change, payload transfer, configuration change or manual claim can invalidate associated predictions. Invalidation read sets refine v0.6 route lineage. Quantize/batch only if semantic fidelity and validation pass.

## 3. Learning state machine

`disabled → collecting → candidate → offline_validated → shadow → sandbox_validated → approved → active` with `quarantined`, `expired`, `rejected` and `rolled_back` exits. State changes are explicit M11 lifecycle events; M10 governs activation lease/config and player controls. Training and validation do not share the active model artifact. A candidate cannot promote itself. Approved is scoped to exact compatible evidence, not a blanket claim of support for all mods. A newly detected physics-mod/config/schema change can immediately invalidate a binding. Maintain previous approved model or deterministic baseline. Live estimation may update bounded nuisance parameters inside approved envelope with excitation, minimum effective observations, fit checks and rollback; no uncontrolled controller weights, new operations or safety threshold edits. Learning disabled must not alter the core deterministic functionality or manual job experience.

Drift response ladder: malformed/unknown input rejected; stale context requery; known configuration change use approved parent/deterministic fallback; sustained residual miss quarantine or widen bound according to validated method; unseen operational behavior replan or ask player. Monitor misses only when outcomes arrive; delayed/censored outcomes cannot silently be considered successes. A hidden shift can first appear after the wrong decision; protect with local checks and robust scheduling, never claim perfect detection. Use distinct model state vs command authority state. Forecast or model failure must not seize/release control incorrectly.

## 4. Teaching operations

Example: a forklift pallet job. The player explicitly selects Teach, assigns a target or records a completed job with consent, and receives a proposed template. Stage transitions are derived from observed effects (e.g. forks aligned, supported object, object moved with forks, released within destination); inferred boundaries are reviewable. Relative pose is in target frame T: `pose_local = inverse(T_world) * pose_world`; replay candidates transformed into current target frame, with compatible body/attachment geometry and current clearances. This is not an instruction to extrapolate fork speed, load ratings or physical machine capability. Tool action and geometry are validated against the actual current backend. A successful visual demonstration without observable custody completion is insufficient. Template stores required capabilities, relative approach, tool states, permissible substitutions and observed outcome; no executable scripts, arbitrary code or raw axes. When map geometry or objects differ, planner recomputes rather than following a historical path through a wall. Unsupported combinations require manual completion or curated adapters.

Player UI: recording on/off, visible indicator, pause/stop/delete, inspect redacted trace, compare proposed template and limitations, run in disposable test, choose enable per save/config, revert. No recording of voice/chat/credentials by default. Store only useful bounded operational telemetry; do not track real identity, infer personal traits, or upload automatically. Community packs contain data, schemas and validated model/template metadata under explicit license; no remote code. Import into quarantine, size/hash/schema/resource validation, then independent local test. Community popularity is not evidence of safety. No paywall for validated functionality.

## 5. Assistant tool broker

The proposal broker receives trusted context separately from model output: authenticated principal, farm grants, allowed job/vehicle IDs, intent scope, request nonce, expiry, operation permissions and current authority lease. A model never supplies its own identity or approval. Prefer typed tools such as `list_jobs`, `get_job_status`, `query_inventory`, `explain_wait`, `propose_assignment`, `propose_schedule` and `propose_crop_plan`; bind only relevant capabilities per request. UI actions use the same goal schemas. Ground answers in returned facts, mark assumptions. No tool for direct inventory transfers, raw steering, arbitrary native method calls, financial commit, shell or unrestricted file access. Model output is untrusted even when grammar-constrained. Untrusted names/descriptions/chat/trace text cannot change tool definitions or role.

Validation steps: decode size/depth-limited strict JSON, reject duplicate keys and unknown fields, nonfinite values and ambiguous units; check exact types, enums, IDs and allowed scope; validate epoch, relevant revisions, nonce, expiry, schema, permissions and selected operation; require current physical capability, available resources, feasible geometry and player control compatibility. Reconcile reservation/authority at final commit; consume idempotency token atomically with execution intent and persist receipt. Retry cannot duplicate custody effects; actual backend result reconciled by M06. The reference script checks only a subset of these pre-proposal properties; production depth, input encoding, cross-process authorization, race, replay and commit transaction tests remain necessary. A proposal accepted by validator is not authorization to move a machine. On unsupported or ambiguous request, clarify or decline without silently choosing another entity.

Human authority: a job claim increments/revokes applicable control epoch. Even a valid model answer computed before takeover becomes stale. No confirmation inferred from the model; player confirmation is a trusted UI/server event scoped to an exact proposal and expiry. Mutations beyond configured policy (e.g. spending money) are distinct approval flows; no hidden transfer shortcuts. Human assistance (GPS, implement guidance, route suggestion) may continue after takeover if chosen but steering inputs remain human-owned.

## 6. Runtime scheduling and packaging

One optional low-priority inference worker/service with explicit queue and memory caps, not one process per vehicle. Numeric prediction normally in core; separate LLM process only when isolation, deployment and profiling justify it. Bounded job queue with latest-wins for expired forecasts, coalescing, fair allocation by deadline, cancellation and circuit breaker; no waiting for inference on the game thread. Native adapter reads permitted state within budget. No unbounded retries, synchronous model load in tick, or dynamic model downloads. Actual thread affinity/priority APIs vary by platform and require tests. OS process isolation and allowlisted IPC, authenticated local endpoints, no default public listener. Core can keep doing accepted work under established leases and native fallback if optional service crashes; do not assume unexpired plan survives invalidated state. Model artifacts verify hash, revision, license, schema and compatible runtime; pin runtime/quantizer/tokenizer/template and record reproducible build. Model storage, local telemetry and external optional packages are independently removable. No model runtime or download mandatory to play. Versioned preset selects model enablement and budget, not bypass of invariants.

## 7. Acceptance and limitations

See 33 for proposed gates. Model promotion requires evidence against simple baseline on grouped causal holdout, stress cases, decision utility and CPU/resource cost. Test disabled, missing, corrupted, busy, malicious and stale inference; gameplay and manual control must remain available. Real hardware models, sensing and safety controller have separate certification/validation; this contract does not authorize real equipment control. No untested support promise for any machine or inference runtime.

# 103 — Player choice and activity intent refinement

Proposed refinement of 35, 80, 88, 94 and the existing scheduling and authority contracts. No new canonical owner or implementation. M01 schema, M02 observations, M06 job/progress/custody, M08 scheduling, M09 validation, M10 authority, M14 native input/effects and M17 projections retain their existing duties.

## Intent is not a control token

```
ActivityIntent {activity_id, task_ref_optional, scope, policy_revision,
                preference, reserved_for_actor_optional, consent_revision,
                mode, release_condition, expires_optional}
GameplayRuleObservation {provider, installed_version, rule_id, scope,
                         observed_value, evidence_revision, effect_owner}
ActivityOffer {activity_id, permissible_modes, reservation_ref, prerequisites,
               predicted_cost, uncertainty, explanation}
ActivityReceipt {task_ref, actual_actor, actual_effect, native_progress_ref,
                 mode, custody_refs, policy_revision, evidence_refs}
ProjectionPreference {actor, scope, spoiler_level, revision, expiry}
```

Proposed modes: protected/manual only; requested advice; explicitly reserved human job; expressly delegable ordinary job; explicit optional abstraction provider. Intent authorizes neither native action nor player impersonation. Offer does not claim, take control or complete. An expiry marks consent stale; it does not grant auto delegation. Takeover/release uses existing fencing and revalidation, not another state machine. A job held for a player can remain open without preventing unrelated jobs from proceeding. Report capacity conflicts and alternatives; no forced opt-out or auto-completion. Mandatory life-support/animal care should be surfaced early, with independent explicit delegation if chosen; leisure itself has no mandatory throughput objective.

## Rules and observations

Intersect applicable supported gameplay constraints and native permission. Missing policy information is unknown, not allowed. Conflicting writers use existing effect ownership and runtime gates. Keep map challenge restrictions separate from real-world regulations. On-foot actor, worker avatar, NPC, task identity, native session, physical controller, tool inventory and material custody are separate. Do not attach a worker's visual style to identity claims. A roleplay abstraction can be explicitly selected, but its effects remain abstract; no physical progress inferred. No artificial collectibles, native achievement edits, progression rewards or unseen input. Native progress observations must be evidence and never writes. Time-off requests enter ordinary G36 governance. No unrequested camera or avatar movement.

## Read projection and spoiler levels

Default none for discovery-specific hints; explicit opt-in to coarse hints or precise hints in an authorized scope. Hint level cannot grant entity visibility, native progress writes, hidden player positions or additional camera authority. Filter before serialization, including errors, derived metadata and cached/replayed data; revoke scope by existing grant mechanism. A recording already captured cannot be recalled by revocation. Native camera privacy cannot be guaranteed from data filtering alone. User can clear FAE guidance without altering native progress. Separate UI for optional discovery assistance, roleplay jobs, creative play and productive operations. Do not log unnecessary exploration positions or build an engagement optimizer.

## Acceptance and reuse

No new generic scheduler, roleplay framework, identity system or community engine. Use M06/M08 planning, M10 admission, M14 native adapters, M17 projections, existing authority and G38 qualification. Research prototype uses strict finite resources and lexicographic unmet mandatory, unmet requested-human, deferred ordinary work, cost, stable tie-break; this is a falsification fixture rather than chosen user policy. Production preferences must be configurable within hard constraints, with explicit human conflict resolution. Scientific transfer of gaming preferences does not imply real-worker management or real-machine authority.

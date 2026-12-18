# 35 — Player authority, read projections and Studio contract

Proposed v0.8 refinement to 07, 14, 20, 29 and 32. This document defines interfaces and intended invariants, not implemented runtime behavior. Preserve the canonical owners in 12. M06 owns task progress/custody, M07 reservations, M08 scheduling, M10 authority/command admission, M14 actual native ownership/actuation/input, M17 optional read-side rendering. No new mandatory engine. M01 owns the schema; M09 independently checks feasibility and permissions. Earlier simpler control mode definitions are UI presets, not authority primitives.

## 1. Control and play contracts

An actor is a human authenticated session, FAE controller, supported native controller, or external adapter with explicit capability and permissions. A spectator is not an actuator actor. A task claim reserves an operation and its agreed resources; it grants no physical control by itself. Native ownership is observed from the engine; FAE leases can never override it. A job may remain assigned when motion changes owner, e.g. player takes wheel while FAE continues dispatch. Task reservation, native network owner, per-channel lease, actor permission, occupancy and material custody must remain separately represented.

Proposed records (field names illustrative, types to be finalized in M01):

```
ControlProfile {machine_configuration_id, desired_channel_modes, human_override_policy,
                explicit_resume_required, profile_revision}
ChannelSet {channels, coupling_groups, supported_owner_modes, exclusive_native_hooks}
Lease {world_epoch, entity_generation, channel_group, owner_session, fencing_token,
       native_owner_observation_revision, permission_revision, expires_monotonic}
TakeoverRequest {request_id, actor, machine, requested_channels, expected_profile_revision}
HandoverReceipt {request_id, observed_native_owner, revoked_tokens, granted_tokens,
                 checkpoint_ref, accepted_channels, unavailable_channels, outcome}
JobClaim {task_id, task_revision, actor, agreed_mode, reservation_refs, claim_state}
Guidance {task_id, plan_revision, route_ref, configuration_revision, next_action,
          expected_pose, constraint_annotations, eta_distribution, observed_progress}
```

Modes: human, advisory (human plus guidance, no actuator), native assistant, FAE controller, coordinated mixed control. Distinguish UI mode from owner identity. Input noise threshold and native cruise behavior need validation; never interpret inactivity as consent to auto-resume. Manual input takeover path must revoke conflicting automation before next conflicting adapter write. For native ownership transitions, freeze new FAE commands, invoke documented supported handover, observe actual result and issue new token only after checks. No force-entry workaround. If channel grouping is unknown, treat it as exclusive or unsupported. Commands bound to world epoch, generation, current fence, correct session, action sequence, permission revision, finite units/ranges and expiry; recheck at actual adapter commit. Native/manual action cannot be impeded by external inference or OBS. Atomic coupled-channel transition or rollback with explicit failure; no partial optimistic grants. If runtime cannot arbitrate between native helper and manual input, disable cooperative control on those channels. No time-based unattended re-engagement after player release. Explicit handback requests confirm current observed state, reconcile physical progress/custody, cancel superseded proposals, replan and then acquire valid authority. Server, not client assertion, checks permissions. Disconnect policy per farm/task: stop/hold, abandon job while preserving occupancy, or reacquire only with pre-authorized policy and observed safe game state; never equate disconnect with delivery. Map modifications/deletion or changing attached equipment invalidate affected channel models. Preserve player view and control during observer disconnect.

### Input and guidance presentation

In-game Lua menu and HUD use native controls/actions and support remapping. Offer keyboard/controller navigation, visible input focus, localized string keys and units, non-color-only status, scalable text where supported. Separate driving display from detailed planning. Guidance shows route and maneuver intent; no steering mutation in advisory mode. GPS route, motion and actual progress are canonical shared references from M04/M05/M06. A deviation updates route/ETA and occupancy, never forcibly repositions player. Native cab/PDA integrations optional; generic HUD available without prepared vehicle. Claim/skip/filter jobs by preferred activity and equipment; hold favorite equipment without inventing stock. Keep normal contracts vs internal tasks and explicit game vs modeled economics distinct. Optional remote dashboard submits authenticated proposals to ordinary M10 admission; Studio has no such token.

## 2. Scoped state projection and replay

```
ProjectionHello {schema_versions, actor_session, requested_view, capabilities}
ProjectionGrant {projection_id, world_epoch, scope_revision, schema, expiry, redaction_policy_id}
Snapshot {projection_id, world_epoch, scope_revision, projection_seq, source_revision,
          game_tick, sim_calendar, monotonic_observed, entities_with_generations, view_status}
Delta {projection_id, world_epoch, scope_revision, base_projection_seq, projection_seq,
       source_revision, typed_changes, observed_tick}
OperationalEvent {world_epoch, source_seq, task_id, kind, observation_refs, outcome,
                  source_game_tick, sim_calendar, causal_refs}
```

Projection sequence is per scoped stream; filtered events do not create false global gaps. Source revisions are separate provenance, not substitute sequence. Full snapshots atomically replace read-side view after schema/scope/epoch/sequence checks. Deltas apply only on matching base and next contiguous sequence; on missing base, mark stale, stop advancing deltas until fresh valid snapshot. Duplicate/stale packets cannot roll back state. Resync should use a newer sequence or explicitly authenticated reset handshake, not arbitrary same-sequence conflicting state. Epoch/scope change requires explicit new grant and purging local caches/queued views, not trusting larger numbers from arbitrary packet. Server filters before serialization; metadata/error responses must not leak other farms. Client-side scope rejection is defense-in-depth, not a security boundary. Display interpolation can operate on authorized fresh samples only and may freeze/fade on missing targets. Interpolated data is never fed to validators, completion or actuator command paths. Separate durable operation event delivery (bounded queue + explicit gaps/reconciliation) from coalescible pose updates. Do not block game tick on observers. Sample rate, message sizes and memory limits negotiated and measured. Compression/caching optional after correctness. No second authoritative ledger in UI.

Clock domains: physics/game tick and simulation calendar differ from monotonic host timeout, media PTS and wall-clock. No arithmetic across domains without explicit mapping; pause, time acceleration, restart and reconnection change mapping segments. Sequence establishes order within epoch. Record observations and operation receipts with IDs, solver/profile/model versions, config hashes and seeds. Decision replay (core computation), telemetry replay (read reconstruction), video replay (actual captured media), scenario replay (fresh simulated execution) are separate artifact kinds. No assumption that game physics is deterministic or that telemetry is a savegame. Never replay commands against live world. Replays scoped and opt-in, retention/quota configurable, manifest with missing intervals, redaction, source build, licenses and data availability.

## 3. Creator and spectator control

```
ObserverProfile {projection_grant, local_camera_capabilities, rendering_tier,
                 allowed_subjects, forbidden_zones, style, manual_pin, motion_preferences}
ShotCandidate {shot_id, subject_ids, observer_local_pose, lens, visibility_evidence,
               allowed_scope, cost, expires_at, feasibility_status}
ShotDecision {observer_session, shot_id, reason, selected_at, hold_until,
              source_observation_refs, fallback_kind}
MediaAnchor {recording_id, world_epoch, game_tick, sim_calendar, local_media_pts,
             monotonic_capture_time, discontinuity_id}
ClipRequest {event_id, approved_recording_scope, requested_window, policy_revision}
ClipReceipt {event_id, status, actual_media_path_if_confirmed, actual_interval, anchor_refs}
```

Tier 1 map/telemetry no 3D renderer. Tier 2 separate licensed/supported observer client renders its own camera; no physical control and no player camera mutation. Tier 3 secondary render/export only if supported native API and measured capacity. User controls recording/broadcast starts and stops. M17 director may move its own camera and switch pre-approved OBS scenes, never move an actor or initiate operations. Scope/visibility hard filter; style-based utility with switch costs and dwell. Current invalid → cut to feasible candidate or slate/map irrespective of dwell. Explicit user override allowed within scope; release returns to causal director. Manual persistent pin behavior (hold vs one shot, privacy fallback) to be tested separately; synthetic oracle only tests one-step pins. Camera path collision/occlusion checked independently from vehicle collision validator; M03 shared geometric primitives. Observer target lost/revoked → immediately hide affected overlays and use approved fallback; frame privacy needs actual renderer proof. Cinematic observer must not use an in-world drone actuator. Physical drone sensors are a normal operation with separate authority.

OBS integration protocol discovery, local auth, allowlisted scene IDs and replay actions, bounded command queue, manual override, no stream keys in logs. Scene switch only after configured enable; no unsolicited stream start. Clip success only after OBS receipt/event or verified file; record failure and dropped frames without blocking autonomy. Default no audio capture of voice chat by FAE; streamer explicitly configures capture source. Hide private fields server-side, separate camera-visible privacy from data redaction, opt-in shared broadcasts. No assumption of simultaneous rendering, spectator license exemptions, always-on game sessions or cross-platform script support. Adaptive sampling and optional camera cost budgets: shed view work before simulation control. Loss of observer, encoder or overlay connection cannot mutate operations, reservations, lease or economic state.

## 4. Integration and deduplication decisions

| Candidate overlap | Canonical contract | Disposition |
|---|---|---|
| Native input, GPS assist, AD/CP drivers, FAE trackers | Channel ownership, M10/M14 | Integrate or mutually exclude conflicting writers; no duplicate driver |
| WayPoint GPS, CP GPS, Real GPS | Guidance from M04/M05 | Same route proposal; adapter displays only; no separate planner |
| Farm Operations Dashboard, VDTelemetry, VDTerminal, web UI | M02/M06/M08 read projection | Reuse/export through one authorized adapter; no separate stock/task state |
| Subcontracting and game missions | M06 job identity and effect, M14 permissions | Reuse native mission state and payouts; internal work provenance distinct |
| Camera mods and observer director | M17 local camera contract | Integrate only compatible hooks; profile and restore prior camera |
| OBS overlays, capture, streaming, encoders | M17 approved media interface | Delegate to OBS; no homegrown encoder or stream-control layer |
| Core trace, telemetry replay, video markers | M10/M18 trace + M17 presentation | Reuse causal event IDs; separate semantics, privacy and retention |

These are responsibility decisions, not a source-level merge recommendation. Reuse subject to license, actual API capability and independently passing compatibility tests. 18 canonical modules unchanged; no separate player/creator planner. See 36 for next gates.

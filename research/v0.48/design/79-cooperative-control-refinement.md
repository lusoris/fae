# Cooperative-control refinement (v0.21)

Additive refinement of 14, 20, 35, 65, 76. No changes to canonical owners or runtime implementation. M01 types; M02 observations; M06 task/custody; M07 reservations; M08 planning; M09 independent verification; M10 authority/journal; M14 actual game and native input; M17 read-only Studio; M18 evidence. No new canonical ledger or mandatory package. G38 qualification before adoption.

## Orthogonal contracts

`DeviceSession {ephemeral_id, profile_revision, native_context_revision, capabilities, fresh, error}`. Profile is local and opt-in; no device serial broadcast. Input sample includes session/axis/type/monotonic time/quality. Device capability is not game permission. Calibration and effect policy local; never silently activate hardware effects. Adapter may offer a capability, not assume one. Virtual wheel pose and FFB output are distinct.

`ControlOffer {task_ref, machine_configuration, channel_groups, desired_modes, rationale, required_ack, expires}`. All motor/implement channels default to native/manual unless explicit approved delegation and verified owner hook. Unknown coupling -> exclusive/native. Advisory route displays are read-only.

`Lease` extends 35 only with validated coupling-group and actual provider identity/revision; every commit must bind world epoch, entity generation, session, current permission revision, native owner revision, fence, sequence, deadline and payload identity. Admission at submission is advisory. Actual effect authority verified in native execution context immediately before writing. If native ownership can change between validation and write without a serializing hook, unsupported; cannot fix with a remote lock alone. Exact duplicate of a completed command returns same receipt if known, no repeated effect; conflicting duplicate refused. Timeout/unknown -> reconcile by actual observation and native effect owner; no blind retries.

## State transitions

`manual/native -> requested -> pending_native_confirmation -> FAE_active` only after explicit approved request, no conflicting native writers, new token, observation and reconciliation. `FAE_active -> revoking -> manual/native` local input or explicit takeover revokes fence before next conflicting FAE commit, stops optional FAE haptics, preserves work/custody/reservations; no external model dependency. During unknown native transition do not write affected channels. On leave -> hold/unclaimed or authorized independently observed mode, never default auto. Replan after current pose, attachments, loads, ongoing animation and remaining work; only explicit confirmed handback issues new fence. Device reconnect, focus return, zero input, native entry, save reload and planner recovery do not independently grant authority. If a player is not an eligible controlling actor (e.g. passenger), do not assign authority merely because inside vehicle. If native input/FFB cannot be separated, disable new assist; do not block native play.

## Multiplayer, time and output

Native server permission gate controls proposals; client claims or selected farm not authorization. Per-farm visibility grants; read path cannot acquire leases. Reconcile save revision with authoritative native effects, invalidate ephemeral session tokens on restart or rollback, separate host monotonic expiration from game time. Protect resource occupancy after expiry. Stream sequences scoped per projection; gap/epoch/scope invalidates views, OBS authorization is independent. Capture approval and clip receipt separate from start/finish command, no replay of stale operational events. Keep original studio contract. Real-world hardware control is explicitly outside FS25 validation; no transfer of game authorization into a machine control permit.

## Testable invariants

No conflicting writers per validated coupling group; no stale/revoked/expired/duplicate effect; no uncontrolled automatic reacquisition; claim and occupancy independent; no physical custody fabricated; no inaccessible mandatory secondary input; no inference required for manual override; native operation remains available if optional UI/sidecar fails. Each is an empirical gate at runtime, not established by this draft. Synthetic handover model checks only one group and serialized abstract transitions. A separate acceptance suite must exercise paired native and mod writers, timing, actual state, session, device and renderer paths.

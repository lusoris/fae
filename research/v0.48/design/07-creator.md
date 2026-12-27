# 07 — Creator, spectator and multiplayer mode

## User experience

The farm runs continuously while the player walks around, drives a machine manually, watches a second screen or streams a separate directed view. The observer is a consumer of autonomy events, never an authority over machinery. Support passive viewing without the AI changing jobs merely to produce dramatic shots.

### Three delivery tiers

1. **Telemetry and tactical view:** local browser map with vehicles, progress, tasks, reservations, alerts, stock, times and explanations. OBS browser source with clean overlays. Can run without extra FS25 rendering. VDTelemetry [S07] is evidence for a game-to-dashboard path.
2. **Independent cinematic observer:** a separate rendered FS25 multiplayer client, when supported by game license, client API and host behavior, joins the same farm as a restricted observer. Dedicated server/host runs authority. Main player remains free to move. Test unattended observer, camera switching, permissions, disconnect/reconnect, focus and game pause/empty-server behavior. A second client can incur an additional license, render load, network bandwidth and mod synchronization requirements.
3. **Advanced render options:** multiple simultaneous viewpoints in one client only if the documented renderer supports them. No assumption of off-screen render targets or a headless dedicated server producing video. A separate external 3D tactical replay is an alternative, with its own asset rights. Do not modify executable or bypass client restrictions.

## Event-driven camera director

Inputs: active work, route progress, interesting state transitions, machine pose, player-visible permissions, camera shot history and visibility. Outputs: shot intent (follow, orbit, overview, roadside, field edge, fixed time-lapse, cab view where permitted), duration, camera target and overlay metadata. Camera actuator runs on observer client only. Collision/occlusion avoidance for camera, safe smoothing, minimum shot durations, no flashing cuts, manual override and graceful fallback to map overlay. Auto-director scores task relevance, motion, framing and diversity; optional templates or LLM commentary only from verified facts. User may select quiet ambient farm, operator view, documentary, logistics, or incident-debug mode.

OBS WebSocket provides documented scene switching/control [S28]. Use local authentication, allowlisted commands, no stream keys in telemetry. OBS and encoder settings are separate from the planner. A camera integration is not required for autonomy to operate. Stream overlays show measured vs predicted values and redact player IDs/private server info. Viewer chat cannot control vehicles unless a separate explicit permissioned, game-only voting feature is developed; never expose real machine controls.

## Concurrency and authority

Server/host owns mission state and machine leases. Player input immediately revokes autonomy for that machine; planner redispatches other jobs. Observer has read-only scope. Disconnect of observer does not pause work. Sidecar loss triggers bounded Lua behavior and reconciliation. Capture event logs and camera selections by simulation timestamp. Replays show reconstructed telemetry; actual video replay requires recording, not just an event log. Time-lapse is an optional separate output and must not misrepresent actual rate of work.

## Acceptance scenarios

- Player walks near operating machinery, enters a leased vehicle, drives away, leaves it, and explicitly returns it to autonomy.
- Observer tracks a combine while player drives another tractor; camera changes do not modify player camera or input.
- Observer disconnects or OBS fails while farm continues; no lost jobs, no new machine commands from observer.
- Second client unavailable → telemetry stream continues; no promise of a full cinematic feed.
- Large fleet, 2D overlay, second rendered client and encoding compared to autonomy-only baseline; CPU/GPU/frame-time/network metrics recorded.

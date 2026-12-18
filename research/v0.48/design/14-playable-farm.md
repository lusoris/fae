# 14 — Playable farm, mixed-initiative autonomy and authority

**Status:** design proposal, informed by published research and existing FS25 features, no runtime validation. This document supersedes any earlier interpretation in which human interaction is a fallback only.

## Product invariant

FAE automates the farm, never removes the game from the player. Every eligible task can be human-assigned, delegated to automation or carried out jointly. Human participation is a normal resource in the scheduler, not an exception. Do not optimize away the work the player wants to do. The planner must be useful even with autonomous driving entirely disabled. No artificial compulsory player labor, no compulsory LLM or external dashboard, no requirement to leave the game running unattended. Fully autonomous means within verified capabilities and the user's operating policy, not unconditional operation of any unknown mod.

Native FS25 steering assistance [S74], Courseplay GPS Extension [S75], Follow Me [S76] and the agricultural human–robot collaboration review [S77,S78] provide comparison baselines. The latter research explicitly treats operator awareness, ergonomics, productivity and safety as interrelated. Adjustable autonomy experiments outside agriculture [S79] inform the workload hypothesis but cannot establish a result in FS25 or on real farms.

## User-facing modes (orthogonal to realism preset)

| Mode | Authority and experience |
|---|---|
| Manual/free play | No FAE actuator ownership; unclaimed player actions remain valid. Observe effects and update the plan. |
| Manual job | Player claims actual task, controls all actuators; optional turn-by-turn road GPS, field/implement guidance, target poses, loading instructions, ETA and progress. |
| Assisted | Player controls vehicle; opts into a bounded function (e.g. native guidance, speed limiter, section control) when supported. |
| Cooperative | Distinct controllers own distinct validated actuator channels, e.g. player steers a harvester, FAE dispatches the support fleet; implement automation optional. If channel independence cannot be proven, use exclusive vehicle ownership. |
| Autonomous | One controller executes the accepted task; player may reclaim at any moment under game authority. |
| Supervisor | Allocate work, set policy, request plans, acknowledge exceptions and optionally act on jobs; no requirement to drive. |
| Spectator | Read-only tactical map, external overlay, optional independent observer camera; cannot accidentally acquire control. |

Allow local, multiplayer and farm-specific policies: `manual_only`, `offer_to_player`, `auto_allowed`, `auto_only_when_unclaimed`, `approval_required` per operation or machine group. Let players choose interesting job classes (driving, harvesting, lifting, forestry, drones, construction, maintenance) and indicate availability. Human tasks are optional reservations with expected duration and configurable slack, not exact commitments. Show alternatives and consequences, not penalties for playing slowly. Distinguish gameplay preference from mandatory constraints. Native worker costs remain authoritative where the game charges them; do not secretly remove them or invent transfers.

## Shared task lifecycle

`proposed → eligible → offered → reserved → executing → verified → completed`, with `blocked`, `paused`, `cancelled` and `replan_required` as explicit transitions. A task ID survives handover. Task progress comes from actual observations (work polygon coverage, object identity, quantity, vehicle position and attachment state), not just the driver's reported completion. Separate task claim, machine-control lease and resource reservations. A player can manually do the work without claiming it; reconcile observed effects and prevent duplicate dispatch. Permission checks remain server authoritative and farm scoped. In multiplayer a claim is atomic; conflicting claimants get an explanation, not silent reassignment.

### Handover contract

- Local game input/authority overrides an automation request; automation stops writing affected commands promptly. Delayed messages from old authority epochs are rejected. Never wait for the LLM or sidecar to acknowledge emergency/manual takeover. Do not automatically restart upon leaving a vehicle.
- Keep independent emergency/collision checks appropriate to the game mode and engine capabilities; manual driving itself should not be invisibly overridden. Announce assisted channels and their limitations. In real-world work, these game semantics are NOT a substitute for independently validated safety controls.
- For deliberate handback: pause new commands; observe current pose, speed, articulation, attachments, controls, material custody, active animation and remaining task; invalidate stale trajectory and plan from actual state. Acquire a fresh epoch only after valid conditions. A crane holding a log may need a task-specific hold/put-down procedure; never assume all tools can simply brake. If unsupported, ask player to finish the maneuver, then resume.
- Revoking a lease or timing out does not make physical space or a trailer free. Retain occupied reservations until observation confirms clearance. Uncontrolled/manual/NPC vehicles remain dynamic obstacles. If player takes a trailer from a reserved job, show the affected dependencies and reassign if feasible.
- Sidecar loss: local game fallback stops automation at a compatible safe pause; existing native manual operation remains available. No repeated input fighting or silent auto-resume. Save/reload requires fresh authority and observation reconciliation.

## Interfaces

Job board in game: task purpose, cargo/field, machinery, route distance/time estimate, prerequisites, claimed-by, priority, dependent machines, play/manual/assist/delegate, pause/resume and visible reason. No need to alt-tab. Dashboard and wheel/pedal/key/controller support rely on native input and documented action bindings; validate input conflicts with mods, rebinding, cruise control and steering assists. Road GPS uses route graph and route recalculation on deviation; field guidance uses actual implement geometry and coverage. Give a practical overview and optional detailed operating instructions (turn lane, dock angle, correct fill unit, load sequence); no new command path in Studio. Optional voice/text intent cannot override validation or transaction permissions. Accessible overlays (text not color alone), localization, adjustable notification thresholds, low-distraction driving HUD, no automation spam.

## Joint examples

1. Player drives grain truck; autonomous cart delivers into the trailer, physical load observed; GPS gives silo destination and correct loading/unloading pose; player returns job mid-route; machine replans from current location.
2. Player combines; autonomous service unit predicts fill and arranges an appropriate rendezvous without taking ownership of player's steering. Player changes row, support unit backs off and replans.
3. Player works a forestry crane with controller; scheduler reserves truck and loading bay; loaded log IDs/cargo pose are verified before autonomous truck can depart. Player can claim next delivery instead.
4. Human runs low-loader for construction or a ferry; robots continue fields, production and stores. Manual action with unavailable actuator adapter does not become a fake automatic action.
5. Player builds, landscapes or explores freely while farm runs. Map changes invalidate routes/reservations. Idle observer may broadcast separately; no requirement to control a vehicle.
6. Multiple players pick their preferred jobs; manual takeover, reconnect, server pause, and manual reassignment cannot duplicate ownership or stock.

## Research and acceptance

Compare native GPS [S74], CP extension [S75], Follow Me [S76] (documented single-player limit), native AI and AD/CP. Audit vehicle-specific control hooks at runtime. Test manual wheel/pedal input and camera changes during every operation family, then takeover while driving, reversing, moving unload, carrying suspended material, flight/landing, rail and docking. Test simultaneous claims, disconnect, stale command, blocked approach, cancellation and restart. Hard gate: zero duplicate accepted actuator owners and zero stale post-revocation commands in tests; material conservation; no unauthorized transactions; no hidden takeover. Measure end-to-end override latency against game tick, tracking effort, interruptions, operator workload, perceived agency and satisfaction (opt-in playtests), and actual completion quality separately from efficiency. Track number of human job types supported, not hours eliminated. Objective of a playtest is meaningful enjoyable play, not maximal autonomous percentage. Real-world HRC requires separate hazard analysis, authority/training, human factors and certified protection.

# 04 — Universal machine and operation model

## Requirement: all machines, not a vehicle whitelist

The compatibility unit is a **machine configuration and operation**, not a brand or a vehicle name. A tractor with a front loader, rear implement and two trailers is a different configuration from the same tractor alone. A locomotive or crane is not forced into a tractor steering abstraction. The objective is maximum coverage of every base-game, DLC and modded vehicle, placeable, production and service action accessible through legitimate APIs. Unsupported actions must be visible and extendable. There is no guarantee that arbitrary opaque mod scripts or all DLC expose sufficient control.

### Capability discovery and evidence

1. Inventory vehicle types, specializations, attachments, joints, fill units/types, action events, work areas, discharge/trigger nodes, fold states and geometry through supported engine APIs. Verify availability on server and client.
2. Construct an attachment and kinematic graph; collect dimensions, joint limits, offsets, collision envelope, work width and modes. Include tool/boom/pipe posture and current load. Do not derive dimensions from visual branding.
3. Match known capability contracts against actual fields, methods and preconditions; read mod configuration and declared APIs where permitted. Never execute arbitrary unknown event handlers to discover their meaning.
4. Establish compatibility levels per operation: `observed`, `inferred`, `declared`, `tested`, `unsupported`. A manifest alone is not proof of support. Unknown capability → assist/manual action or a reproducible adapter request.
5. Learn bounded physical parameters in the simulator using safe test areas; attach evidence, game/mod versions, configuration hash and confidence. Invalidate upon mod update or configuration change.
6. Allow small declarative third-party manifests, signed or reviewed adapters for exceptional semantics, and a community compatibility registry. No arbitrary code downloaded automatically.

## Locomotion and machine families

| Family | Model and additional capabilities |
|---|---|
| Conventional tractors, cars, trucks, combines | Wheel steering, traction, braking, speed/gear constraints, attached tool geometry |
| Rear steering, articulated loaders, skid steer, tracked machines | Rear/articulated/skid kinematics, posture-specific envelope; test slip and oscillation |
| Tractor-trailer, dolly, road trains, multiple implements | Joint graph, axle positions, swept-volume collision, forward/reverse feasibility, jackknife limits |
| Harvesters, forage and root crop machinery | Work posture, processing throughput, pipe/discharge location, moving rendezvous and fill coupling |
| Balers, wrappers and bale collectors | Bale ejection, object tracking, ownership, pickup, wrapping, stacking and storage |
| Front loaders, telehandlers, forklifts, excavators, cranes | Reachable workspace, joint controls, fork/bucket/tool attachment, payload state, approach and grasp/placement primitives; stability not inferred from a car model |
| Forestry machines | Tree/harvest head interaction, cut/collect, grapple, forwarder, log trailer, processing; dedicated domain adapter and later real-world scope review |
| Rail | Track-constrained motion, train consist, loading positions, schedules, station reservations, rental/control APIs; separate from road navigation |
| Boats, aircraft, special transport if exposed by mods | Explicit motion model, documented control surface and scenario tests; otherwise unsupported |
| Static equipment | Production, conveyor, pump, loading dock, gates, scales, silos, power, maintenance service; no vehicle drive interface required |

## Composable task primitives

- Mobility: start, stop, park, drive, reverse, yield, convoy, follow, reposition, approach, dock, retreat, couple, uncouple, attach/detach, recover.
- Configuration: unfold/fold, lower/raise, turn on/off, open/close, extend/retract, select fill type, set application rate and work width, operate sections, change modes. Each includes explicit pre/postconditions.
- Material transfer: receive, discharge, fill, empty, tip, pump, convey, load/unload, transfer between moving machines, exchange containers, weigh, store and retrieve. Handle solid bulk, liquids, gases if supported, bales, logs, pallets, animals and other game-specific entities. Never equate liters and kilograms without material density.
- Manipulation: identify object, approach pose, grasp/engage, lift, carry, place, release, verify occupancy. Use game APIs and validated tool-specific kinematics; general-purpose object manipulation is a distinct research milestone, not a simple extension of pathfinding.
- Field work: cultivate, plow, subsoil, seed/plant/transplant, fertilize, lime, spray, weed, roll, mow, ted, windrow, bale/wrap, harvest, remove stones, mulch, irrigate where supported, specialty rows and orchards.
- Livestock: feed, water, bedding, manure/slurry, transport, supported stable actions and animal product collection. Do not claim biological welfare validation.
- Production and services: resource delivery, factory recipe scheduling, input/output stock, warehouse and retail shipping, contracts, vehicle refuel/charge/repair/wash, procurement, rentals, leasing, sales and expenses subject to permissions and spending limits.
- World changes: construction/landscaping/demolition only with explicit authorization and supported APIs; update occupancy and access paths. No automatic irreversible land or asset transactions by default.

## Operation contract and example

Every task declares required capabilities, input and output materials, source/destination, required access pose, resource/time reservations, authority, preconditions, completion evidence and compensating action. Plan on actual capabilities; a goal can be infeasible.

Example: move harvested grain from combine to a silo. The scheduler predicts fill times, chooses compatible available cart, reserves rendezvous trajectory and silo slot, executes verified discharge, observes both fill levels, books material transfer, routes cart and checks stock delta after unloading. On full silo, cancel reservation, choose approved alternate or hold; do not repeatedly dump or create grain. Moving unload, stationary docking and unloading to a trigger are separate operation variants of the same contract.

## Compatibility test matrix

For each machine configuration: identify → safe idle → manual takeover → mobility → attachment → operation → cancellation → save/load → multiplayer. Test representative native vehicles first, then representative DLC and community models. Matrix dimensions: game build, map, mod fingerprint, machine config, operation, load, grade, weather, traffic, server/client, connection state, results, trace hash. Report percentage of **tested combinations**, not percentage of all mods in existence.

Reference manifests in `contracts/` are draft syntax examples; they deliberately do not claim a real asset was verified.

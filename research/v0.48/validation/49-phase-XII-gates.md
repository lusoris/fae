# Phase XII gates — infrastructure and map coverage

All gates unverified in FS25. Reference oracle only; no real site design.

| Gate | Required evidence |
|---|---|
| F01 Site inventory | Map/save/build, terrain, footprints, protected regions, ownership and actual native ports; compare against editor and runtime. |
| F02 Placement | Native ownership, overlap, snap, leveling, construction state and costs; failed previews do not mutate save. |
| F03 Swept clearance | Mixed-length vehicles, articulated reverse, port approach and exit, slopes; independent geometry and native collision checks. |
| F04 Layout optimization | Exact small fixtures and scalable alternatives; compare route-aware costs and feasibility, not centroid distance alone. |
| F05 Material handling | Real loading, unload, staging and blocked spawns; physical receipts and observed stock; no default virtual transfer. |
| F06 Capacity | Shared extensions/compartments, throughput, peak arrival and failures; queue and actual stock reconciled. |
| F07 Yard access | Pedestrian/player and NPC crossings, direction rules, reserved bays and emergency access; player can drive or walk. |
| F08 Dynamic expansion | Stage construction with current operations, access and capacity; no silent route invalidation. |
| F09 Authorization | Proposal-bound approval and map scope; protected edits, stale revisions, disconnect, failures and repeated requests. |
| F10 Recovery | Backup and restore on disposable save, observed partial side effects and idempotent reconciliation; no blind repeat or fake atomicity. |
| F11 New map export | Versioned authoring package, source provenance and licenses, references, coordinates, proper editor/version, TestRunner and exact archive new-save load. |
| F12 Offline | Planner and neutral export usable without MapToPlay or other cloud provider; optional adapter failures degrade cleanly. |
| F13 Installed census | Enumerate all documented classes and installed content/actions where permitted, map dispositions and test statuses. Unknown remains visible. |
| F14 Compatibility | Construction, placeable moves, storage, TerraFarm, navigation, DLC, multiplayer and permissions across versions. |
| F15 Research transfer | Jurisdiction/site-specific design review, relevant standards and measured facility data; no real hardware or structural execution. |

The facility oracle uses pre-screened pads, two width classes, undirected graphs and invented costs; compares Dijkstra and Floyd-Warshall on 100 random graph variants and evaluates five candidate road-upgrade alternatives. 1,536 legal discrete pad assignments, Manhattan baseline route infeasible for the large machines; exact optimum on candidate set only. Buffer experiment uses batched abstract units, no losses, partial admission, and waiting inventory stays on vehicles. Additional abstract map patch tests do not demonstrate real game transaction safety. See experiments/README.md.

G08 promoted to substantial initial screen, G01/G32/G35 remain open. Next major research track is water/hydraulic networks and energy systems; maintain full gameplay census and return to every uncovered domain. Final deduplication deferred. Expand papers via DOI references and scholarly databases; no full-text/systematic review claim. No engine runtime, editor, actual map, real facility geometry or safety evidence available.

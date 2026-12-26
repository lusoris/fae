# Phase XXII proposed acceptance gates

All gates open unless explicitly bounded reference. Native tests require actual installed game, mods and consent; no physical actuation. Run same scenarios with manual, native, compatible mod, and FAE-assisted configurations; hold out machine families and record exact game/mod versions, configuration and performance.

| Gate | Test | Required observation |
|---|---|---|
| MAN-01 | Topology census | Identified frames, joints, coupling groups and unknowns across held-out machine configs |
| MAN-02 | Configuration revision | Attachment/fold/config changes invalidate stale proposals |
| MAN-03 | Mechanical pairing | Correct coupler class, approach and observed lock, failed alignment remains uncompleted |
| MAN-04 | Service connections | Required PTO/hose/data/brake states, unavailable provider explicit |
| MAN-05 | Conflicting writers | Native, Manual Attach variants, IC and hydraulic mods; one authority per effect |
| MAN-06 | IK branches | Independent oracle, joint bounds, wrap, singular/degenerate/unreachable; synthetic unequal-link subset passed |
| MAN-07 | Trajectory continuity | Branch transitions, rates, acceleration, coupled joints, base motion, timeout |
| MAN-08 | Swept geometry | Full 3D link/tool/payload vs dynamic obstacles; point-circle synthetic subset passed |
| MAN-09 | Allowed contact | Correct phase/tool/material, no collision suppression |
| MAN-10 | Hydraulic demand | Shared flow, power, saturation and thermal/load proxies vs observed native or independent reference |
| MAN-11 | Payload/support | Measured game mass, attachment topology, stability limits only with evidence |
| MAN-12 | Physical handling | Actual pickup, load, custody, transfer and observed release; no position shortcut |
| MAN-13 | Material conservation | Bucket/loader/discharge destination receipt and spill/uncertain state |
| MAN-14 | Manual participation | Explicit requests, no fake avatar, takeover and handback retaining load |
| MAN-15 | Save/MP/authority | Actual server writer, epoch, late join, reconnect, unknown outcomes and native effect ordering |
| MAN-16 | Work-area coverage | Nominal, visited, active, accepted unique area, repeat passes distinct |
| MAN-17 | Quality evidence | Per-operation metric and provenance; measured vs native aggregate vs shadow/unknown |
| MAN-18 | Stale/duplicate observations | Replay, conflicting receipt quarantine, destructive state and out-of-order cases; monotonic exact-duplicate subset passed |
| MAN-19 | Agronomic/industrial comparison | Held-out ground truth, measurement coverage and adverse cases, no proxy as fact |
| MAN-20 | Biomimetic comparison | Same substrate/payload and operating conditions, conventional null, wear/damage/energy/throughput |
| MAN-21 | Shared library admission | G38 pinned revision/API, license, dependency, allocation and performance checks |
| MAN-22 | CPU and UX | p50/p95/p99 frame/plan budgets, bounded failure, manual operation without sidecar |

Next: G28/G29/G36 benchmark/evidence infrastructure, headless simulation and clock domains. No final architecture freeze or deduplication; G01–03/G38 still P0. Source screening is not a full systematic review or certification.

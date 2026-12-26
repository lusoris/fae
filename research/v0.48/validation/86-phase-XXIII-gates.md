# Phase XXIII proposed gates

All open except explicitly bounded reference subsets. No installed runtime tests.

| Gate | Test | Required observation |
|---|---|---|
| SIM-01 | Native version census | Actual FS25 build, DLC/mod, TestRunner compatibility |
| SIM-02 | Clock mapping | Observe physical dt, game time, calendar and leases separately |
| SIM-03 | Pause | No unintended operation or lost authority when paused |
| SIM-04 | Empty server | Actual per-provider progression, connected/empty/paused cases |
| SIM-05 | Time scale | Compare fuel, wear, travel and production under same work |
| SIM-06 | Sleep and calendar boundaries | Missed/crossed callbacks, opening hours, months, season rollover |
| SIM-07 | Permission and protected play | No unauthorized scale change or skip past farm/player limits |
| SIM-08 | Conflicting clock writers | One effect owner, supported conflict/disable and restore |
| SIM-09 | Exact event ordering | Simultaneous noncommuting operations, stable IDs, bounded microsteps |
| SIM-10 | Event skipping | Independent tick equivalence; synthetic constant-rate subset passed |
| SIM-11 | Thresholds and integration | Analytical/independent reference, crossing and step convergence |
| SIM-12 | Coupling | FMI flags, early return, loops, unknown rollback, conservation |
| SIM-13 | Checkpoint | Exact boundary/unknown receipt, interrupted write and recovery; small subset passed |
| SIM-14 | Restart and epoch | Native state reconciliation, no replay of external effects |
| SIM-15 | Random streams | Reorder/parallel subset equality, distribution tests, paired design |
| SIM-16 | Parallel equivalence | Deterministic discrete outputs, numeric tolerances, bounded memory |
| SIM-17 | Performance | Repeated actual wall time, CPU/RAM/energy, workloads and failure counts |
| SIM-18 | Model calibration | Held-out trace, uncertainty, transfer error and validity envelope |
| SIM-19 | Corpus governance | Licenses, privacy, provenance, disjoint grouped holdout |
| SIM-20 | Artifact reproduction | Clean environment and independent reviewer, retained negative results |
| SIM-21 | Branch isolation | No simulation effects in native/real state; stale proposal rejection |
| SIM-22 | Long-run soak | Multi-season persistence, drift, queue and memory bounds |
| SIM-23 | Reuse | G38 interface/license/build qualification, no duplicate evidence or orchestration |

Next: G30/G34 interoperability, security and operational trust boundaries, then software/dependency lifecycle and community/release tracks; G01–03 native tests require installation access. G37–39 remain separate. All benchmarks and proposed dependency choices provisional.

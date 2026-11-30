# First vertical slice: acceptance scenarios

Proposed test inputs for the existing P00–P17 plan. All are pending unless accompanied by actual runtime evidence. They do not introduce new canonical requirements or claim new scientific research. Reference exact original contracts and gates before implementing. Use disposable copies of owned saves and normal documented game operations; no real actuators.

| ID | Scenario | Minimum observable evidence | Relevant packages |
|---|---|---|---|
| VS01 | Read-only installed census | Version, platform, map/save/mod IDs, capabilities/unknowns; no game state mutation | P01 |
| VS02 | Sidecar unavailable or stale | Manual play remains usable; no new stale commands, explicit degraded status; local safe handback | P02/P04/P05 |
| VS03 | Player accepts grain delivery | Actual task claim, normal input, guidance, route deviation, actual source and payload and destination deltas; no forced takeover | P05/P06/P07 |
| VS04 | Supported autonomous delivery | Same task/custody semantics as manual; verified physical movement and accepted quantity, no fabricated completion | P06/P07 |
| VS05 | Partial unload or full destination | Record only accepted quantity; remainder remains physically with carrier; no duplicate dispatch/debit | P07/P10 |
| VS06 | Mid-job manual takeover | Revoke previous channel token before another write, preserve job identity and actual custody; no auto-resume | P04/P05/P07 |
| VS07 | Duplicate receipt and restart | Idempotent duplicate, conflicting duplicate rejected; reconcile observed native effects after uncertain commit, never blindly repeat debit | P04/P07 |
| VS08 | Two multiplayer claimants | Atomic/scoped claim; unauthorized/stale claimant denied; no forced vehicle entry | P04/P05 |
| VS09 | Road closure/placement change | Affected route/clearance invalidated by actual revision; unaffected routes retain validity when justified; replan or guide manually | P06/P08/P12 |
| VS10 | Permission expiry or lease revision | Separate owner/tenant/operator/contract scopes; recheck before action and safe handback when rights revoked; preserve past physical receipts | P04/P07/P12 |
| VS11 | Game time pause/acceleration/reload | Distinguish game, monotonic lease and observation clocks; no duplicate recurring effects or arbitrary expiry inference | P04/P07 |
| VS12 | Optional provider conflict | One active effect owner, explicit disable or shadow fallback; baseline gameplay unchanged when extension disabled | P13 |
| VS13 | Twin scenario export | Proposed real-world plan distinct from observations and game effects; explicit scope, provenance and revalidation; never send real commands | P17 |
| VS14 | Incumbent comparison | Same pinned map, initial state, configuration, demand and allowed actions; report throughput, actual completion, failures, interventions, CPU/frame-time tails and conditions | P03/P06–P11 |

For each test save the input/configuration and actual observations, expected output and exact code revision. A fixture-only pass is labeled `synthetic`, and cannot satisfy a runtime-only gate. Unknown native APIs, permissions, effect writers, mods and unsupported controls remain unavailable or manual; no fabricated support. Do not publish absolute safety claims or performance improvement without representative measurements. Earlier specialized tests are accessible via the research index and original gate registers.

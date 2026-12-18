# 41 — Interoperability, operational policy and transfer contract

Version 0.10, proposed. Refines 03, 12, 20, 23, 26, 29, 32, 35 and 38. No new core owner, no real hardware action enabled. References in research/40 and register. Not a standards-compliant safety implementation.

## A. Canonical requirements

| ID | Design invariant (FAE-proposed) | Owner / consumers | Source families | Initial verification |
|---|---|---|---|---|
| INT-01 | Each observation has backend, scope, revision/epoch, clock domain, provenance, typed quantity and quality. Unknown is not zero. | M01/M02/M14/M15 | S31,S359–362 | Round trip, missing metadata, stale and wrong-world reject |
| INT-02 | Spatial coordinates include frame, axes, units, handedness and revision; frame transforms explicit with uncertainty. No invented real CRS. | M01/M03 | S359,S362 | Rational transform and frame mismatch reference; actual game probes later |
| INT-03 | Work records and material events are views of M06 journal, not another authority; distinguish intent, prediction, native effect and reconciled effect. | M06/M17 | S351,S358,S371 | Transfer/restart tests; schema round trips, no duplicate commit |
| INT-04 | Discover capabilities from actual machine plus attachments and version; declared support is not proven behavior. | M01/M14 | S21,S354,S368–370 | Unknown/changed attachments invalidate affected plan; runtime census |
| INT-05 | Native game mechanics authoritative. Standards-based realism rules may advise or apply only with explicit preset, one effect writer and supported engine API. | M12/M14 | S331,S334,S370 | Conflicting effect owners rejected; baseline native/manual path |
| INT-06 | Policy composition is scoped and versioned, not numeric max/min across unrelated metrics. Incomparable requirements are unresolved. | M08/M09 | S22–27,S32,S62–66,S333–349 | Rule mapping and intersection oracle; unresolved cannot enable research action |
| INT-07 | Local runtime respects current controller lease, state and operation scope; dashboard/assistant cannot obtain controller authority by supplying a payload. | M09/M10/M14 | S21,S328,S363–364 | Epoch/authority tests retained; adversarial input and stale context |
| INT-08 | Physical operation remains physical, no inventory teleports via import/export or shortcut; compatibility shortcut separately declared. | M06/M14 | S351,S358,S371; user requirement | Observed source/destination/custody; conversion and recovery tests |
| INT-09 | External plans are staged, parsed under resource limits and treated as untrusted proposals. Unknown fields preserved only where safe; unsupported essential fields rejected. | M01/M09/M16 | S31,S351,S361 | Schema fuzz/oversize/malformed tests, no actuation |
| INT-10 | Game and headless commands cannot target hardware; M16 initially only read/record/advisory. No automatic promotion on successful simulation. | M10/M14–16 | S22–25,S345–346,S376–378 | Separate build targets/credentials; deny real execution paths |
| INT-11 | Protective system and safety evidence are independent of high-level planner, optional learned model or external link. | M09/M10, independent external system | S23,S25,S26,S66,S332 | Simulated stop/hold, lease loss; future qualified physical review |
| INT-12 | Source applicability, exact edition, evidence quality and unresolved legal/technical issues persist in M18, with links to internal requirement/test. | M18 | All | Registry validation, provenance, change-impact tests |
| INT-13 | Data export is local and scoped, with explicit user intent and separate physical/simulation provenance; no default uploads. | M10/M16/M17 | S366,S363–365 | Privacy threat model, projection permission changes |
| INT-14 | Capability or ODD changes revoke incompatible queued proposals before acceptance; use actual native/manual rights rather than inventing a separate physical safety authority. | M09/M10/M14 | S24,S328,S345 | Stale profile, missing uncertainty, boundary changes, duplicate messages |

## B. Interface boundaries and example records

- Canonical internal units SI where appropriate, but preserve native FS25 quantities and basis if not physically calibrated. Typed dimensional quantities; never reinterpret volume as mass or wet basis as dry basis. Store exact source unit and conversion rule, provenance and uncertainty. Fractional conversions may round only at explicit I/O boundary. Large integer overflow tested. Economic units game-currency/real-currency distinct. Simulated calendar, monotonic execution clock, UTC and media clocks distinct. Time-zone transformations metadata only; UTC in appropriate exports. Clock reset changes epoch, not historical timestamp ordering across worlds.
- Identity tuple: backend type + save/session/site identity + entity stable ID + generation. A machine profile includes configuration digest and observed supported capability set, native game build/mod list or approved hardware interface/version. `declared`, `observed`, `tested`, `unsupported` distinct. Unknown `hitch` does not equal no hitch. `guidance` not equivalent to `control`; `read` not equivalent to `write`. Negotiated combination capabilities are intersection of parties' compatible capabilities and external permission, never a union. Real approvals are not fields a savegame/model can self-assert.
- Coordinate descriptor includes frame ID, epoch, axis mapping, unit, origin reference, transform version, time and covariance/quality. FS25 map-local coordinate systems stay local. No GIS or ADAPT export that labels them EPSG:4326 without a verified transform/anchor; export local geometry with a clearly documented FAE extension or decline export to formats that require real geodetic coordinates.
- Operation exchange event: operation ID, scope, source event ID, physical material or object identity, status, source/destination, unit/basis, observed delta, conversion reference, timestamp, owner and evidence. Idempotent journal event IDs; do not reconstruct history from current inventory alone. External standard data objects mapped loss-aware; unknown required semantics retained as pending rather than guessed. Native result and forecast stored separately.

### Proposed interface catalogue

| Adapter | Early scope | Explicitly excluded |
|---|---|---|
| FS25 | Native discovered game objects; physical jobs and player guidance; bounded local control | Real bus, safety certification, forged game results |
| ADAPT | Offline read/write task and agronomic data mapping; schema pin and fixtures | Mandatory cloud, fake geo anchors, automatic commit on import |
| ISOXML/TC | Offline task data mapping and comparison with actual licensed schema/fixtures | Live CAN writes or unapproved commands |
| StanForD | Offline forestry production/object records, version and species metadata | Physical forestry control |
| VDA 5050 | Offline job/status/zone mapping experiment and virtual fleet adapter | Replacing independent validation, physical traffic authorization |
| ROS2 | Read-only research sensor data and headless interfaces, explicit frame/QoS | Physical control; dependency in base game |
| SensorThings | Read-only observation projections | External untrusted Tasking -> execution |
| EPCIS | Export reconciled inventory event data | New ledger, shortcut movement |

Implement these only when needed and when version/license review and tests pass. The game-native interchange format is not replaced by eight optional protocol parsers. External protocols can coexist behind common semantic contracts without becoming runtime prerequisites. AEF certification/secure pairing and real manufacturer approvals are out-of-band, externally verified evidence, not simulated by FAE.

## C. Presets vs operating policy vs deployment boundary

Three independent axes, no combinatorial hard-coded product variants:

1. **Realism preset** (standard/enhanced/realistic/research/custom) configures simulation effects and optional constraints; default physical logistics and manual play retained. A player may choose game-native road use, optional realistic transport restrictions and other preferences. Scope is a specific simulated world; no legal interpretation label like `EU-certified`.
2. **Operation profile** declares machine + configuration, task class, mode, geographic/virtual allowed zones, weather/surface/visibility envelope, supervision, observation quality and permissions. Derived from evidence and chosen policies; separately versioned. Native manual activity remains native and is observed even if automatic task infeasible; automation does not punish manual play or silently seize the controls. FAE assistance proposals can decline or show a reason, but user can drive through native game controls subject to actual game rules.
3. **Backend and authority boundary** fixes whether FAE may propose, simulate, observe or execute. `FS25` may execute supported approved in-game actions; `HEADLESS` can simulate; `REAL_OBSERVE` may only ingest authorized read-only data and generate offline advice. A game profile cannot activate physical machine control. Future physical mode must be a separate qualified development and release, not a configurable switch, with independent hardware protection, legal/approval review and tested operator roles.

Policy records contain ID, version, sources, applicable task/equipment/environment, metric definition, unit/basis, effective interval, lifecycle role, uncertainty/evidence requirement, owner, reason code and status (`advisory`, `sim_required`, `future_gate`, `unresolved`). A source category (`law`, `standard`, `guidance`, `research`) is distinct from internal policy. Determine applicable constraints before intersecting them. For commensurate envelopes, intersection must be non-empty and account for observation bounds. Incomparable, expired, unknown or conflicting required facts block the relevant automated proposal, not the entire player session. No aggregation of contradictory country-specific permissions. User-facing reason must explain missing evidence or constraint and alternatives. Independent validator uses current observed scope/epoch before commit; actuator-specific local game fallback has bounded behavior; no real safety claim.

## D. Evidence promotion ladder

L0 documentary metadata/abstract; L1 executable abstract oracle (not real compliance); L2 actual FS25 game trace and benchmark (native physics); L3 independent headless model, with privileged truth confined to evaluator and deliberately degraded observations; L4 replay of real recorded data with authorization and calibration; L5 qualified hardware-in-loop bench with independent protective arrangements; L6 separately approved controlled physical trials; L7 deployment-specific conformity and permissions. Levels are evidence scopes, not a scalar assurance score: each level records what was tested, dependencies, configuration, metric and limitations. An L2 result cannot substitute for L5/L6. No physical operation is enabled by this package. Safety authority cannot be delegated to LLM or learned prediction. A field worker, manual tractor operator and drone may share a planned operation, but each local safety boundary remains domain-specific. Unknown conditions are escalated rather than estimated away.

## E. New deduplication dispositions (supplement D01–D20 in 38)

- D21: ISO/EN/DIN and national adoptions: one technical family in the evidence graph, multiple edition/jurisdiction records; differences remain explicit until full text reviewed.
- D22: ODD, work zones, facility corridors, airspace and rail movement authorization: common policy+geometry/reservation contracts; distinct domain-specific rules and authority, no flattening to one arbitrary polygon.
- D23: ADAPT, ISOXML, StanForD, EPCIS: map to canonical work/material events; preserve external versions, identity and provenance; no second transaction ledger.
- D24: ISOBUS, ROS, VDA 5050, OGC: data/protocol adapters behind M01/M16. No separate scheduler or duplicate planner. Do not dedupe independent hardware protection with software validator.
- D25: Local, geodetic, body and map coordinate systems: one transform kernel with named frames and typed units; no silent fallback.
- D26: International testing families: one benchmark harness, specific fixtures and acceptance definitions; compare compatible metrics only; retain independent oracle and physically verified evidence separately.

These decisions add no modules or required game dependencies. Implement basic contracts first; full external formats and physical integration gated separately.


**Phase X scope correction:** module boundaries and dispositions in this document are provisional. Expanded discovery and appraisal take precedence over final deduplication; see [research completeness challenge](../research/43-research-completeness.md).

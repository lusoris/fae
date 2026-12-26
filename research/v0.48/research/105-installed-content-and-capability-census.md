# 105 — Installed content, capability discovery and evidence denominator (G01)

Date: 2026-11-29. Builds on 13, 18, 25, 37, 43, 50, 91, 94. This is an acquisition refinement, not an installed census. The available environment contains the FAE research archive, not the user's authorized FS25 installation, selected save, proprietary packs or mod collection. The actual installed denominator is **unknown**. Keep G01 partial/P0. No new operation family, canonical module, dependency or runtime write.

## Public evidence and actual enumeration surfaces

| Surface | Observations to acquire | Boundary |
|---|---|---|
| S939, S940 StoreManager | registered item XML reference, originating content context, category, unlock and store metadata | catalogued does not mean owned, loaded, authorized or physically operable; engine loading may be asynchronous |
| S941 TypeManager | type, parent/class and finalized specialization set | missing prerequisites can invalidate types; registration and finalization separate; arbitrary scripts can affect behavior |
| S942 ConfigurationManager; S943 StoreItemUtil | configuration names, selected options, selectable variants, explicit sets | global types are not per-asset options; choices may be conditional and not Cartesian; record unknowns |
| S944 FillTypeManager; S193 FruitTypeManager | effective material/crop definitions, named categories, runtime indices, mod overrides | numeric indices are session-local; same display text is not identity; replacements must invalidate assumptions |
| S70 FillUnit | actual unit capacity, supported materials and tool types | existence of capacity is not acceptance, accessibility, ownership, free space or a physical transfer result |
| S99 VehicleSystem; S945 PlaceableSystem; S210 FieldManager | loaded objects, native lifecycle, preplaced/deleted objects and field/farmland links | not all catalogued assets are instantiated; preplaced, saved and mission-owned assets differ; runtime IDs require lifetime scope |
| S946 official update listing | separate base and DLC published release history, distribution channel | not evidence of installed version or entitlement; source documentation v1.20 is older than published 1.25.1 installers |
| S947 community descriptor example | representative declared store references, types, map IDs, dependencies and scripts | not normative XML schema or runtime proof; dynamic/external declarations may be absent |

Prefer existing legitimate native enumeration and provider adapters over scraping rendered screens or reverse engineering proprietary DLC. Public release history is a candidate list only. Entitlements, actual activation, version, selected map, loaded save and server/client roles require a local receipt. Never redistribute proprietary payloads. Preserve complete failed/opaque entries and provenance locally. Do not ask for credentials, product keys or raw logs with unrelated personal information.

## Discovery is staged, not a boolean

1. Package scope: authorized root, actual platform/build, local metadata, active provider flags and dependency/load-order evidence. Static descriptor only is distinct from a complete package fingerprint. Record missing, unreadable and opaque entries, not zero.
2. Registry scope: after the relevant native loading stage, enumerate effective types, store items, configurations, material/crop registries, mission/job types, placeables, hand tools, environment and map-provided resources; snapshot identity and generation. Do not mutate returned engine tables.
3. Instance scope: configured and attached components, actual fill units, working surfaces, owner/context, observed live state. Unknown custom functions remain unknown. Do not instantiate arbitrary machines on a live save just to inspect them.
4. Applicability: match the existing operations and provider contracts using prerequisites, actual configuration, authority, site geometry and applicable rule profile. Distinguish not applicable from known unsupported, unknown applicability, failed, untested and verified. Missing declared capability is not proof of absence.
5. Qualification: independent positive/negative physical evidence on disposable authorized save, exact artifact/build/variant/role, authority, post-state and cancellation/reload. A signature or declaration cannot promote itself. Preserve historical receipts without treating them as current.

## Acquisition prototype

`tooling/installed_census.py` inventories each top-level entry in an explicitly supplied folder, reading only UTF-8 root modDesc.xml from ordinary ZIPs/unpacked mod directories. Emits local JSON to stdout; no extraction, write to input, Lua, asset parsing, engine macros resolution, network or runtime probes. It captures ordered descriptor declarations including duplicates, script references, dependencies, type specialization lists and other root tags. Opaque files and rejected entries are recorded. Digest covers descriptor bytes only: **not a package/content identity**. Two packages may have identical descriptors and different assets. Do not use digest to establish package equivalence, deduplicate packages or reuse runtime evidence. Unpacked folder name and ZIP filename are provisional labels, not native mod identities. Script references are merely data, not safety proof.

The prototype imposes bounds on package count, archive size, central-directory member count, descriptor bytes, depth and element count; refuses ambiguous/traversal paths, symlinks and DTD/entity declarations. It is NOT a hardened hostile-archive parser: zip central-directory allocation precedes count check, there is no OS sandbox/time limit, directory checks are subject to TOCTOU, Python XML parser version matters, and archive read/CRC behavior has not been fuzzed. Run only against a stable, trusted local copy and with appropriate resource limits; production acquisition must qualify sandbox and parser boundaries (G34/G02). Ordinary folder files are reported as opaque, so use a dedicated mods directory. No private content leaves the machine without consent.

Example (from archive root): `python3 tooling/installed_census.py /path/to/mods > local-census.json`. Keep output local; review/redact before sharing. An inactive package on disk remains activation unknown. Runtime acquisition still required; no game path guessed.

## Synthetic reference

`experiments/census_oracle.py` produces `census-results.json` (stdlib). 14 deterministic package fixtures (two descriptors read, twelve rejected/opaque), repeatability, declarations, no extraction. Five invented qualified identities permuted across 120 registration orders: 600 comparisons between map lookup and independent enumeration, 480 old-index mismatches, zero semantic lookup disagreements. Not measured game load-order behavior. 300 invented coverage inventories, 8,122 pairs: reporting pass rate only among tested pairs overstates known-applicable verified fraction in 278 fixtures. Unknown applicability reported separately; zero denominator yields undefined, not 100%. This tests accounting, not ability to infer applicability. No real game packages or runtime tests.

G01 remains partial until a real versioned local snapshot and qualified applicability matrix exist. G02 next: design and execute bounded bridge/probe reference and establish the actual runtime access blocker. G03 effect ownership, G30 normative/global mapping, G38 full dependency qualification remain partial. No final deduplication.

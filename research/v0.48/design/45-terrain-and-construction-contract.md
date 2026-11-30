# 45 — Terrain work and construction: provisional contract

Phase XI; retains v0.3 operation/authority, v0.4 motion, v0.5 domain provider, v0.6 spatial, v0.8 player and v0.10 policy contracts. These are conceptual extensions, not a new permanent module or API guarantee. Final architecture not frozen. All hardware targets remain prohibited by the game backend. Existing 18 ownership boundaries are a hypothesis only.

## Required entities and units

- `SurveyRevision`: world epoch; frame, datum, horizontal/vertical units, sample geometry, coverage and no-data mask; bare-earth/heap/object/water class; timestamp, observation origin, uncertainty model and spatial revision read set. Never transform a game-local coordinate to WGS84 without an explicit valid mapping.
- `DesignIntent`: immutable version and player/farm owner, allowed construction footprint, approved terrain surface(s)/envelope, design restrictions and tolerance, protected regions, permitted resource and material layers, budget and policy; optional explicit native shortcuts. A plan is not permission to edit terrain. Import/export adapters translate, not own geometry.
- `TerrainWorkPatch`: spatial read/write region including brush influence and machine support envelope, expected terrain/material effects, tool config, access poses, valid time, reservation and expected revision. Desired surface is not observed completion. No overhang/subsurface inference from height field.
- `MaterialState`: canonical material ID and observed game quantity/unit, dry mass estimate or null, water mass estimate or null, basis, volume state, quality, source ID, batch/provenance, conversion origin, confidence and owner. Separate measured game amounts from physical shadow quantities. Source and sink observations enter one canonical material ledger. Explicit transformation, import/export, residue, losses and adjustments; no unexplained disappearance or generation.
- `ConstructionProject`: approved design revision; bill of resources, ordered dependencies, physical jobs, native constructible reference and lifecycle status; completion based on engine-observed stage acceptance. No synthetic financial reward. Manual and cooperative claims use existing authority rules.

## Execution envelope

1. Discover capability and provider, validate permission, machine setup and compatible world/map/DLC/mod revision; absent capability remains unsupported.
2. Request reservation of site patch, tool envelope, loading bay, transport/access and material capacity; maintain human right to take over.
3. Recheck current revisions, material basis, zone and control lease. Authorized Lua runtime drives normal machine action, not a direct edit masquerading as equipment movement. Terrain deformation invoked by selected provider is accepted as a game mechanic; native paid landscaping/build shortcuts separately labelled and only explicitly permitted. Neither planner nor Studio calls terrain writes independently.
4. Receive backend result (may be asynchronous, partial, rejected, ambiguous or unavailable). Confirm observed cargo, actual region and stage; a preview/callback alone not enough. Commit observed events once, keyed by backend epoch/action and revision; repeated acknowledgement cannot double-count. If ambiguous, hold affected jobs, resurvey/reconcile; don't blindly retry irreversible edits. If native changes cannot be rolled back, say so and require repair/replan rather than pretending transactional rollback.
5. Update spatial tile revisions and model effect observations, revalidate intersecting routes/reservations and release only verified resources. Off-path feasibility vs optimality distinguished. Resurvey finished patch to verify tolerance; unknown survey sign or missing coverage not successful completion. For stockpile and terrain quantities that disagree, record discrepancy, do not invent compensating stock.

## Responsibility crosswalk (provisional)

| Concern | Existing logical owner(s) | Refinement |
|---|---|---|
| Terrain and resource state | world, materials | one authoritative observed state, no duplicate soil/earth stock database |
| Site and quantity geometry | geometry, world | versioned surface and volume algorithms; avoid duplicating GIS stack |
| Dig, blade and compactor motion | motion, coverage | shared trajectory and area coverage contracts; mode-specific mechanics |
| Material custody and construction steps | operations | loading, haul, discharge, construction acceptance as generic physical operations |
| Temporary access and space | coordination, motion | common reservations and revision tracking |
| Site options, material allocation, sequencing | planning, domain providers | one optimization framework; construction provider supplies constraints and candidate objectives |
| Independent validation | validation, backend policy | permissions, geometric feasibility, material reconciliations, no real hardware |
| UI, job board, Studio | player/Studio interfaces | shared job state and read-only observation |

Exact names are descriptive references to previous architecture; this does not add a frozen crate list. Design-specific algorithms can live as providers. Use candidate evidence register to decide boundaries after G08 and other adjacent tracks. A provider can be disabled or replaced without losing native gameplay. Dependencies, TerraFarm adapter availability and licensing remain gated.

## Invariants

No action changes geometry without valid authority; no unauthorized cross-farm parcel/stock use; no automatic teleport of material; observed native effects tracked once; unknown material source or destination means hold/report; no real structural certification; player may take over or decline any job; no automatic financial transactions or destructive placement without player policy; no override of another installed provider's effects; recorded evidence has scope/version; no direct hardware control from game. Native action support is a runtime fact, not inferred solely from documentation. Do not add two terrain writers for the same effect.

# 91 — Dependency and evidence lifecycle refinement

Refines existing ownership and dependency admission in 12/38/69; no production module or dependency selected. This contract is a proposal for FAE consumers of Praetor/Horistes/Epitrop/Archeion, not an alternate control plane.

## Identity and scope

A dependency observation includes repository stable ID if available, canonical package ecosystem/path, source commit or registry artifact identity and checksum, version, manifest/lock digests, selected features, target architecture/OS, host/build toolchain and build/runtime/dev/test edge kind. Preserve aliases and historical module paths as observations, not guesses; registry artifact and Git source of same version are separate until verified. A mutable branch/tag is a discovery pointer, not an immutable receipt. Do not treat selected source excerpts as full closure.

An admission row binds a specific requirement, logical owner, intended deployment tier, supported public API, scope/proof exclusions, disposition, test and provenance records, license review, resource budgets and fallback. State progression `candidate -> scoped -> source_inspected -> resolved -> qualified -> admitted` is conditional; `blocked`, `rejected`, `deferred`, `revoked` are explicit. Evidence status is separate from runtime permission. Upstream updates do not automatically renew admission. No dependency admitted here.

## Ownership and execution tiers

- Native Lua adapter: no mandatory external service, network, KVM or AI; sole applicable native writer contract and safe manual fallback.
- Rust sidecar: exact qualified selected features, CPU-first, bounded resource use, separate simulation and game authority. Amussis policy adapter only; Tornus matching admission primitives only, no runtime CAD claim.
- Research: existing tooling candidates Cistula and optional Saeptum, independent stdlib oracles and pinned datasets. Research code does not run in the game loop.
- Optional UI/services: selective Golusoris/Sveltesentio only when independently justified. No dependency on Go control plane for manual operation.
- Development: Praetor canonical policy/context, Horistes shared workflow interfaces, Epitrop bounded task intake, Peritia selected skills, Archeion evidence. Do not link private/internal Go packages to FAE or create parallel services. Optional media separate.

## Qualification and change impact

Construct directed graph `consumer -> input`, including source, codegen, native/toolchain, assets, datasets, model, CI policy and environment inputs where relevant. Separate runtime and test closures. Revalidation set contains changed nodes and all reverse-reachable consumers of changed inputs under the relevant scoped graph. Unknown/dynamic dependencies, changed graph construction, failed provenance or incomplete coverage force broader checking; cyclic build graphs are a blocker for topological scheduling, not silently pruned. Deterministic stable keys identify tasks and bind exact inputs to evidence. Matching upstream receipt only satisfies its original scope; consumer integration and game authority tests remain independent.

Receipt key must cover package source and version, selected resolved inputs, features, target, toolchain, command and fixture/policy digests. Real receipt additionally includes signer/builder, schema, result status, execution coverage, time and evidence artifact hash, revocation policy; a trusted verifier is required. Cache key is not a cryptographic signature or license decision. `skipped`, missing, failed, unsupported or revoked results are not pass. No reliance on version-only equality, same filename, global latest, partial platform pass or source hash alone. Keep independent validation when source is shared. No unsafe cross-target substitution. Use upstream interface locks rather than inventing a second generic workflow schema. Report actual cold/warm build elapsed time, CPU, memory, output size, latency distributions, and correctness; no speed estimate from graph cardinality.

## Bounded upstream change proposal

Each work package includes stable requirement+owner+artifact contract key, baseline evidence, exact source scope, gate and maximum budget, explicit exclusions, stop reason, next dependency and fallback. Check existing active/completed tasks before submission. No blanket issue generation or all-fleet build. Canonical shared primitives may change only after reviewed public API/ownership and upstream consumer tests; FAE-specific policy/state stays in FAE. Consume exact approved release/commit after downstream qualification. Roll back to pinned prior release or disable optional provider; preserve savegame compatibility and manual gameplay, no silently weakened semantics. Keep missing corpus blocker explicit; no private contents in distributable pack. The queue is a proposal, not a dispatch action.

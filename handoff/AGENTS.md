# FAE coding-agent operating instructions

## Mission

Build modern, offline-first, free, modular physical-operations framework; first target Farming Simulator 25. Must serve human who wants to play, not only automate game. Support manual job guidance, assisted work, mixed human/automation operations, full delegation within observed capabilities. Same operation + resource semantics for roads, fields, loading, production, forestry, construction, later domains. Keep long-term bidirectional real-farm planning vision; game never authorizes real actuators.

Owner direction (latest): **hand research to coding agents, start actionable engineering**. Stop adjacent-domain research phases, artificial saturation targets, repeated mega-plans. Carry uncertainties into tasks; gather targeted evidence only when it changes implementation decision. Never erase prior scope; staged vertical slices, not all features at once.

## Operating rules

1. Before any change: read `controller/START-HERE.md`; check target repository, its actual AGENTS/operator files, CI, open changes, existing governance. Pack = evidence + starting sequence, not replacement for repository rules. Conflicts -> controller with concrete evidence. Never overwrite uncommitted work or reset branches.
2. Reuse before implementation. Inspect authorized user repos + existing crates, then incumbent game mods + external libraries. Pin commit + blob/line receipts; examine manifests/features, licenses, tests, performance, API fit. Shared library where justified; no second scheduler, geometry kernel, unit library, event system or policy engine. Repository name proves no capability. No copying restricted code, game assets or dependencies merely because visible.
3. Keep 18 existing **logical** owner IDs M01–M18 + work packages P00–P17 until traceable architecture decision changes them. Not 18 mandatory crates or services. Prefer Rust-first modular monolith + documented Lua game adapter; choose actual IPC + boundaries only after probes. Python experiments = test references, not mandatory runtime dependencies. Core play needs no cloud/LLM/GPU; no monetized feature gates.
4. One authority per physical actuator channel/effect, scoped to actor, entity generation, backend, epoch. Native game observation + permissions = authoritative. Manual takeover never waits for sidecar or model. Issued command != completed job. Physical material, custody, actual receipt mandatory unless native abstraction explicitly labeled. Never teleport or silently create material/money to make automation succeed. Prior observed effects persist through retries + cancellations.
5. Separate observed, inferred, forecast, scenario state. Unknown != zero. Version units, clocks, geometry, rights, world revisions. Game values + synthetic test coefficients != real engineering data. Separate optional realism owners; prohibit double application. No real-world certification/physical control claims from game tests.
6. Prefer independent validators, small exact oracles, observed baseline comparisons. Record failure cases, performance tails, measured limits, source provenance, rollback behavior. Verify with actual game/runtime before saying supported. Disposable saves for mutations; explicit scope/approval for destructive edits; play stays possible without sidecar/AI.
7. Deliver small, reviewable, testable changes. Controller allocates ownership/write paths; agents run parallel only on disjoint files or pre-agreed contract versions. No uncontrolled dependency additions, speculative abstractions, broad rewrites, unsafe shortcuts, repeated planning loops. Respect existing CI, pinned deps, reproducible builds, REUSE/SPDX, signed receipts where established. No auto-publish or merge without repository policy + authorization.

## Entry points

- [Controller start](controller/START-HERE.md): immediate execution sequence.
- [Original module ownership](evidence/recovered-early/12-deduplication.md) + [work packages](evidence/recovered-early/17-implementation-plan.md): provisional baseline; no new competing canonical scheme.
- [Reuse audit](controller/REUSE-FIRST.md): inspect repositories before adding code.
- [Acceptance scenarios](controller/ACCEPTANCE.md): first vertical slice + high-impact negative tests.
- [Machine-readable registry](registries/work-packages.json), [module registry](registries/modules.json), [task dispatch](registries/dispatch.json), [search tool](tools/search.py).
- [Recovery limitations](receipts/RECOVERY.md): missing cumulative parent != complete.

Per agent task report: exact scope, repository/commit, existing implementation/reuse disposition, touched files, tests executed + results, remaining blockers, next smallest executable step. Record proposed vs observed. Blocked on native access -> deliver read-only or headless fixture + precise reproducible runtime probe; never invent API behavior. No global novelty or coverage percentage claims from this pack.

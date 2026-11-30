# FAE coding-agent operating instructions

## Mission

Build a modern, offline-first, free and modular physical-operations framework, initially for Farming Simulator 25. It must be useful to a human who wants to play, not just automate the game. Support manual job guidance, assisted work, mixed human/automation operations and full delegation within observed capabilities. Use the same operation and resource semantics for roads, fields, loading, production, forestry, construction and later domains. Preserve the longer-term bidirectional real-farm planning vision, but never authorize real actuators from the game.

The owner's latest direction is to **hand research to coding agents and start actionable engineering**. Stop generating adjacent-domain research phases, artificial saturation targets, or repeated mega-plans. Carry uncertainties into tasks and gather targeted evidence only when it changes an implementation decision. Do not erase prior scope; use staged vertical slices instead of attempting all features at once.

## Operating rules

1. Read `controller/START-HERE.md` and check the target repository, its actual AGENTS/operator files, CI, open changes, and existing governance before modifying anything. The pack is evidence and a starting sequence, not a replacement for the repository's rules. Conflicts go to the controller with concrete evidence. Do not overwrite uncommitted work or reset branches.
2. Reuse before implementation. Inspect authorized user repos and existing crates, then incumbent game mods and external libraries. Pin commit and blob/line receipts, examine manifests/features, licenses, tests, performance and API fit. Use a shared library where justified; do not build a second scheduler, geometry kernel, unit library, event system or policy engine. Do not assume a repository name proves capability. No copying restricted code, game assets, or dependencies merely because they are visible.
3. Retain 18 existing **logical** owner IDs M01–M18 and work packages P00–P17 until a traceable architecture decision changes them. These are not 18 mandatory crates or services. Prefer a Rust-first modular monolith and documented Lua game adapter; choose actual IPC and boundaries only after probes. Python experiments are test references, not mandatory runtime dependencies. No cloud/LLM/GPU required for core play; no monetized feature gates.
4. One authority per physical actuator channel/effect, scoped to actor, entity generation, backend and epoch. Native game observation and permissions are authoritative. Manual takeover cannot wait for the sidecar or a model. An issued command is not a completed job. Physical material, custody and actual receipt are mandatory unless a native abstraction is explicitly labeled. Never teleport or silently create material/money to make automation succeed. Prior observed effects persist through retries and cancellations.
5. Separate observed, inferred, forecast and scenario state. Unknown is not zero. Version units, clocks, geometry, rights and world revisions. Do not equate game values or synthetic test coefficients with real engineering data. Separate optional realism owners and prohibit double application. No real-world certification/physical control claims from game tests.
6. Prefer independent validators, small exact oracles and observed baseline comparisons. Record failure cases, performance tails, measured limits, source provenance and rollback behavior. Verify with actual game/runtime before saying supported. Use disposable saves for mutations, explicit scope/approval for destructive edits, and preserve play without sidecar/AI.
7. Deliver small, reviewable, testable changes. Controller allocates ownership/write paths; agents may work in parallel only on disjoint files or pre-agreed contract versions. No uncontrolled dependency additions, speculative abstractions, broad rewrites, unsafe shortcuts, or repeated planning loops. Respect existing CI, pinned deps, reproducible builds, REUSE/SPDX and signed receipts where established. Do not auto-publish or merge without repository policy and authorization.

## Entry points

- [Controller start](controller/START-HERE.md): immediate execution sequence.
- [Original module ownership](evidence/recovered-early/12-deduplication.md) and [work packages](evidence/recovered-early/17-implementation-plan.md): provisional baseline; no new competing canonical scheme.
- [Reuse audit](controller/REUSE-FIRST.md): inspect repositories before adding code.
- [Acceptance scenarios](controller/ACCEPTANCE.md): first vertical slice and high-impact negative tests.
- [Machine-readable registry](registries/work-packages.json), [module registry](registries/modules.json), [task dispatch](registries/dispatch.json), [search tool](tools/search.py).
- [Recovery limitations](receipts/RECOVERY.md): do not treat missing cumulative parent as complete.

For each agent task: report exact scope, repository/commit, existing implementation/reuse disposition, touched files, tests executed/results, remaining blockers, and next smallest executable step. Record what is proposed vs observed. When blocked on native access, deliver a read-only or headless fixture and a precise reproducible runtime probe instead of inventing API behavior. No global novelty or coverage percentage claims from this pack.

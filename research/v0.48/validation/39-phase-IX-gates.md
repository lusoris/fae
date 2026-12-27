# 39 — Phase IX gates and remaining research

This pass does not close P00 or any actual runtime gates. Previous 18 work packages remain. Source audit data is pinned, selected text inspected, candidate decisions recorded. The next planned domain is global standards, real-world interoperability and independent simulation validation; then final integrated planning, while open research remains visible.

| Gate | Required evidence | State |
|---|---|---|
| IX01 | Pinned tree receipts, counts, exact file matches, fork path diff | Initial pass completed for listed trees only |
| IX02 | Token-pair reproducibility using local authorized checkouts | Two remote probes completed; local full corpus unavailable |
| IX03 | Full function/AST near-miss scan with precision/recall fixture, excluded vendor code | Open |
| IX04 | Fork history/common ancestor and all significant new algorithm changes | Partial tree comparisons; open |
| IX05 | Semantic and provenance clustering including math, rights, game hooks and duplicate effects | Initial 20 decisions; full audit open |
| IX06 | License clearance by version, asset, model and transitive component | Open; unknown-license copying blocked |
| IX07 | Candidate Rust dependency graph per target, selected features and footprint | Open; no Rust build in this environment |
| IX08 | Runtime comparison of native/AD/OD/CP/forks and human-unload add-ons on same fixtures | Open |
| IX09 | UAL/native material handling distinction: actual physical cargo chain, observed pose and custody | Open; direct reposition source evidence only |
| IX10 | VDT exporter/bridge evaluation: freshness, scope, reconnect, stale commands and supported OS | Open |
| IX11 | Mod hook collision, load ordering, exact engine build and ownership matrix | Open |
| IX12 | CI provenance, lockfile/SBOM, license/advisory audits and repeat-build proof | Open |
| IX13 | Migration/import, disabled sidecar, save roundtrip and uninstall no hidden authority | Open |
| IX14 | Normalized source-family aliases and two successive scope-bound saturation passes | Open |

Search log 2026-11-29: GitHub repository search terms `FS25_AutoDrive fork:true`, `Courseplay_FS25 fork:true`, `FS25 WorkflowManager`, `FS25 FieldJobPlanner` (no result for final term; prior issue report retained). Exact tree queries for 11 repos. Selected source reads; one over-batched request hit tool call cap and was retried for remaining high-value files. No exhaustive fork discovery. Web queries for GeoRust, pathfinding, rich VRP, OR-Tools, HiGHS, Rust ONNX, SQLite, clone-detection research, Tree-sitter and Cargo governance. Search results were screened for official docs and original repo/project pages. No binaries built; no solver benchmarks from new libraries. Full literature and standards text review, real game runtime, actual streaming and model inference outstanding.

Future code audit can run `tooling/source_audit.py` with authorized local checkouts; this independently verifies pinned tree counts and exact/fork hash comparisons using Git. Token results can be reproduced with `--pair` file pairs. The self-test only validates comparison mechanics on tiny synthetic fixtures. It does not establish clone detection recall. See tool limitations.

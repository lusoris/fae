# 130 — Acceptance evidence and bounded handoff contract

This refinement adds review indexes only. Existing M01–M18, P00–P17, FAE-R01–R06, operation and evidence boundaries remain canonical/provisional as previously stated. No new service, generic receipt implementation or work-package namespace.

## Three different objects

1. **Requirement**: original document, qualified row key and independent scoped assertion. One row can have multiple assertions; retain the original row, source digest and unresolved qualifiers. Route is not equivalence.
2. **Evidence**: immutable artifact/trace, source/build/dependency/feature/target and installed provider scope, fixture, method, observed unit and clock, tolerance, result, known limitations, reviewer. Reference existing shared receipt infrastructure where qualified; no new signing layer. Separate synthetic, host-only, native and real/qualified normative evidence. Signed evidence does not confer execution permission.
3. **Work tranche**: existing package and scoped deliverable, exact linked requirements, known prior evidence, missing prerequisite, owner and review/rollback boundaries. Not a ticket per assertion. Dedupe against controller's real active/planned work using existing requirement/owner/artifact contract; never infer current queue state from this static bundle.

## Status and closure

- All imported gate rows are not adjudicated for current production. Historical bounded passes remain in original documents; no false downgrade or promotion. Candidate routing permits review, never effect or implementation authority.
- An assertion may be verified only for the scope and evidence class supported by compatible evidence. A single execution can discharge multiple compatible assertions after explicit mapping and reviewer decision; no matching on short labels, similar text, passing CI, or source count alone. Changed dependencies, fixture, model, build, policy or installed provider require impact review.
- Missing/opaque, failed, timed-out, skipped, unreviewed and not applicable remain distinct. Not applicable requires positive scope evidence; accepted deferral requires an explicit recorded decision and cannot convert the requirement into a pass. Preserve original tests and negative controls.
- Do not promote an entire package until its scoped exit test and all mandatory applicable assertions are verified, prerequisite receipts checked, blockers resolved or explicitly accepted as deferrals outside the claimed scope, and independent review recorded. Game execution never grants real-world authority.

## Intake frontier

A single active tranche by default, after existing work check and explicit operator authorization. P00 scope intake first; collect known source and license blockers, use existing 60-public-repo evidence rather than repeat it. P01 requires actual installed copy and authorized read-only observation; no claim of access or automation. P02/P03 define transport and comparable measured baselines, before production architectural selection. P04 common contracts and authority, P05 player experience, P06 route guidance, P07 physical transport. Optional branches and scoped release validation retain inherited prerequisites. P12/P16 conditional pools resolve against actual domain/release selection, not all future work. P17 fixture work may be earlier; physical transfer requires separate approval and independent standards/safety review. The proposal explicitly does not change any controller queue.

## Verification index

`registers/acceptance-gate-index.json` indexes the historical structured corpus. `registers/implementation-handoff.json` retains the plan rows, proposed dependencies, 18 per-package review views, receipt requirements, open frontier and initial proposed tranche. `tooling/consolidate_acceptance.py` is read-only by default and emits results to stdout; `--write` only regenerates two research indexes. Scope exclusions and all original documents remain authoritative; this is not a comprehensive prose-requirement parser.

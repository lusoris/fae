<!--
SPDX-FileCopyrightText: 2026 Lusoris
SPDX-License-Identifier: EUPL-1.2
-->

# P00: reuse audit

This is the reuse-first audit for work package P00
([handoff/registries/work-packages.json](../../handoff/registries/work-packages.json)),
run under the rules in [handoff/controller/REUSE-FIRST.md](../../handoff/controller/REUSE-FIRST.md).
Before fae writes a module, it checks whether a maintained project already
does the job. Each candidate gets one receipt with one decision: `reuse`,
`adapt`, `external_reference`, `reject` or `unknown`.

Status: partial, not yet the reuse gate.

Short answer: no published receipt marks a component for reuse yet. Three
fleet projects are design references only (`external_reference`). Two are
`unknown`: `plurano/cistula` waits for its test suite to run, and
`vidiko/alveus` has no framework code yet. The two incumbent FS25 mods are
benchmarks whose open problems become fae's acceptance targets. None of the
seven comparison classes in REUSE-FIRST is fully compared; two are partial
(see [Comparison classes](#comparison-classes)), so this audit does not yet
decide that the in-game modules must be written in fae.

- Checked: 2026-11-30. Each fleet candidate was read at the commit named in
  its receipt. The incumbents were judged from repository metadata and issue
  trackers, not from their source.
- Receipts: [receipts/](receipts/), one JSON file per candidate, keys from
  [handoff/registries/reuse-receipt-template.json](../../handoff/registries/reuse-receipt-template.json).
- Test: [tests/test_p00_receipts.py](../../tests/test_p00_receipts.py) checks
  every receipt and checks that this page is its template,
  [reuse-audit.md.tmpl](reuse-audit.md.tmpl), rendered from the receipts, byte
  for byte.

## Reproduce

```sh
python3 -I -m unittest discover -s tests -p test_p00_receipts.py -v
```

The test reads only files in this repository. It checks:

- the set of published receipts, their keys and field types against the
  template, the decision vocabulary, full 40-digit commit ids, module ids
  against [handoff/registries/modules.json](../../handoff/registries/modules.json),
  and `files_and_lines` rows of the form `<path>:<line>` or
  `<path>:<first>-<last>`;
- that `reuse`, `adapt` and `external_reference` name a module, and that
  `reuse` records a test command that ran and passed: the command, its source
  line, the test count, a log committed under `runs/` and that log's sha256.
  Text that says `not run` never counts;
- the incumbent clusters: integer issue numbers and counts, no repeated
  cluster, issue or row, and every row and open count against the published
  issue snapshot;
- every snapshot row, cited or not: four fields, no repeated issue, the order
  stated below, and blank lines only where stated;
- that this page equals [reuse-audit.md.tmpl](reuse-audit.md.tmpl) rendered
  with `string.Template`, byte for byte. Any other difference, including line
  endings and the final newline, fails and names the first differing line.
  The page and the template are each read up to 100000 bytes and must be
  UTF-8. The slots hold the repository, commit, modules, decision and licence
  of each decision row, the receipt counts by decision, the repositories in
  the module coverage table and its uncovered list, the incumbent, cluster
  name, count, open count and issue numbers of each cluster row, every count
  in the screening tables, the counting sentences, the label and status of
  each comparison class with the class counts that follow from the statuses,
  and the issue total of each snapshot. Each slot is used once, the slots and the data are the same set,
  and in each table row the slots sit in their own row and column order;
- that the audited counts add up (verdicts to the organisation totals,
  held-back receipts to fourteen minus the published ones); that the comparison
  classes are exactly the items of REUSE-FIRST, each with a known status; that
  the template states `Status: partial, not yet the reuse gate.` on a line of
  its own while a class is not compared, and drops that line once every class
  is compared; and that the existing user implementation is not compared while
  the screening left repositories unknown;
- that no receipt, snapshot or page holds a Steam account id (17 digits
  starting `7656119`), an email address, or a home folder path: one under
  `/home`, `/Users` or the root account's home, a Windows profile path (a
  drive letter, then `Users`, with either slash), a tilde path, the HOME or
  USERPROFILE variable, or the Proton prefix user name. A home folder anywhere
  else, for example under `/export`, is not caught.

Each check has a planted defect that must fail it. All other page text is
template prose and is not compared with the receipts: the Why and Pain point
columns, the module notes, the licence decisions, the leads, the release
cadence and the unresolved items. The SPDX header is template prose too, and
`reuse lint` covers both files.

The pinned commits can be read back from the forge, metadata only:

```sh
gh api repos/<owner>/<name>/git/commits/<commit> --jq .sha
```

The seven commits in the decision table were read back this way on
2026-11-30; each returned itself.

The fleet receipts were written by reading each candidate's licence,
manifests, README and source at the pinned commit. The incumbent receipts
come from repository metadata, release tags and issue trackers; their source
was not read. No candidate was built and no candidate test suite was run, so
every test command in the receipts is marked `not run`.

## How candidates were found

All repositories of the four fleet organisations were screened by
description, language, fork and archive state against the module list. The
organisation counts come from
`gh repo list <org> --visibility public --limit 1000 --json name --jq length`
and the same command with `--visibility private`, recounted on 2026-11-30
with equal results; they change as repositories are added. The screening
rows are not published: a list of the public rows would name the private
repositories by difference, and those names are withheld.

| Organisation | Public | Private |
| :--- | ---: | ---: |
| lusoris | 21 | 26 |
| plurano | 11 | 7 |
| tekmora | 9 | 11 |
| vidiko | 10 | 2 |
| Total | 51 | 46 |

| Screening verdict | Public | Private |
| :--- | ---: | ---: |
| deep (read in full or noted as a lead) | 10 | 4 |
| reject (no module overlap, fork or archived) | 39 | 31 |
| unknown (overlap not decidable from the screening inputs) | 2 | 11 |

Fourteen candidates received a receipt: twelve fleet repositories and the two
incumbent FS25 mods. This page names public repositories only. Seven receipts
are published in [receipts/](receipts/). The other seven are held back and
counted below, without names: three cover public repositories and four cover
private ones.

## Decisions

| Repository | Commit | Modules | Decision | Licence | Why |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `plurano/cistula` | `eefc8fd726fce921f3d0af283e7ffad76e96def8` | M18 | unknown | EUPL-1.2 | Standard-library Python helpers (`sha256_file`, strict `read_json`, atomic writes, `run` with a time limit) that fae's repository tools now repeat; `reuse` waits until its test suite passes at the pinned commit |
| `plurano/amussis` | `9464d245ee03903d09620a5db2c72006d53562ce` | M09 | external_reference | EUPL-1.2 | Risk-levelled decision gate with approval and an operator stop; a Rust, Wasm and Go library that cannot load in the game's Lua |
| `lusoris/rhizomorph` | `d476b00849defce2c8ace0ae8748089330a19d0f` | M07, M10 | external_reference | EUPL-1.2 | Lease lifecycle (issue, renew, expire) and priority arbitration of competing commands; a building-automation Rust kernel |
| `tekmora/epitrop` | `6e337a033d1bab5b6750bc53b660ea9741317c6b` | M08, M10 | external_reference | EUPL-1.2 | Bounded acyclic task graph and an append-only event log rebuilt by replay; Go `internal/` packages, not importable |
| `vidiko/alveus` | `2beedfa62682a38f96dcfa207c3645a71e20387f` | none | unknown | EUPL-1.2 | No framework code yet; its clean-room attestation checker is a lead for repository tooling |
| `Stephan-S/FS25_AutoDrive` | `8fc6741a4e5c4cd6dca1104076de124280355563` | M02, M04, M06, M07, M08, M10, M14 | external_reference | MIT | Incumbent route-driving mod; benchmark only |
| `Courseplay/Courseplay_FS25` | `518b0ea1467c50ab5b5c460f4d5a287285039310` | M02, M04, M05, M06, M07, M10, M14 | external_reference | GPL-3.0 | Incumbent fieldwork mod; benchmark only |

Published receipts by decision:

| Decision | Receipts |
| :--- | ---: |
| `external_reference` | 5 |
| `unknown` | 2 |
| `reuse` | 0 |
| `adapt` | 0 |
| `reject` | 0 |

Held-back receipts, by visibility and decision:

| Visibility | reject | external_reference | unknown |
| :--- | ---: | ---: | ---: |
| public | 2 | 0 | 1 |
| private | 3 | 1 | 0 |

The visibility of every named repository was checked on the forge on
2026-11-30, because the receipts record that their inputs did not state it.

## Licence decisions

- `plurano/cistula` (`unknown`): EUPL-1.2, the same licence as fae, so the
  licences match. Matching licences do not remove the licence's obligations:
  if fae distributes or communicates copies of cistula, or of a work derived
  from it, Article 5 of [EUPL-1.2](../../LICENSES/EUPL-1.2.txt) still applies.
  fae must keep its copyright and licence notices intact, include a copy of
  the notices and of the Licence, mark modified files with the date of
  modification, and provide or point to the source. Adoption also needs the
  steps under "Unresolved" before any tool imports it.
- `external_reference`: fae reads the design and writes its own code. No code
  is copied, so the candidate's licence places no terms on fae.
- Incumbents (MIT, GPL-3.0): benchmark only. Their code is not read or
  copied. The inputs were repository metadata, issue numbers, titles,
  labels, comment counts and release tags.

## Module coverage

| Module | Reference in a published receipt |
| :--- | :--- |
| M07 coordination | `lusoris/rhizomorph` (command arbitration) |
| M08 planning | `tekmora/epitrop` (task graph) |
| M09 validation | `plurano/amussis` (permission gate, operator stop) |
| M10 runtime | `lusoris/rhizomorph` (leases), `tekmora/epitrop` (journal replay) |
| M18 lab | `plurano/cistula` (`unknown` until its tests run) |

No fleet candidate in a published receipt: M01, M02, M03, M04, M05, M06, M11, M12, M13, M14, M15, M16, M17.

The incumbent receipts name modules too, but only as benchmarks.

## Comparison classes

[handoff/controller/REUSE-FIRST.md](../../handoff/controller/REUSE-FIRST.md)
lists the classes a decision compares before fae writes new code. This audit
compares the fleet repositories and the incumbents in part: the screening
left 2 public and 11 private repositories `unknown`, and the incumbents'
behaviour is not measured.

| Class | Status | Source or next step |
| :--- | :--- | :--- |
| existing user implementation | partial | the four fleet organisations, screened above; 2 public and 11 private repositories stay unknown at screening |
| native documented functionality | not compared | `handoff/evidence/recovered-early/10-sources.md` S74 (built-in steering assist and AI workers) |
| AutoDrive and Courseplay | partial | metadata, releases and issue trackers; behaviour not measured, source not read |
| forks of AutoDrive and Courseplay | not compared | `handoff/evidence/recovered-early/10-sources.md` S304, S305 |
| installed mods | not compared | ModHub entries S75 and S280 in the same file; the census in [docs/p01/fs25-census.md](../p01/fs25-census.md) compares no mod |
| established external references | not compared | `handoff/evidence/recovered-early/10-sources.md` |
| clean new implementation | not compared | decided per module once the classes above are compared |

## Leads not yet receipted

| Repository | Screening note | When it matters |
| :--- | :--- | :--- |
| `tekmora/praetor` | Governance gates, already adopted (`make verify-all`, lefthook) | reuse in place; no new code |
| `plurano/horistes` | Reusable CI workflow templates | if fae adds CI (M18) |
| `plurano/golusoris` | Go backend framework | only if fae picks Go for an out-of-game runtime (M10) |
| `plurano/sveltesentio` | SvelteKit framework | only if fae ships a web interface |

## Incumbent acceptance targets

The incumbents' issue trackers show where players get stuck. fae treats each
cluster as an acceptance target: a fae feature in that area ships with a test
for the failure. The summaries are paraphrased. Issue numbers refer to each
incumbent's own tracker.

Each receipt's `files_and_lines` rows point into its issue snapshot:
`issues.tsv:N` is line N of [issues/incumbent-autodrive.tsv](issues/incumbent-autodrive.tsv)
or [issues/incumbent-courseplay.tsv](issues/incumbent-courseplay.tsv). The
snapshots hold all 143 and 167 issues fetched on 2026-11-30, sorted by
comment count (most first), then by issue number, with the number, state,
comment count and creation date of
each. Titles and labels are removed. One AutoDrive line is blank because an
issue title ended in a line break; line numbers are kept as fetched.

| Incumbent | Cluster | Issues | Open | Issue numbers | Pain point |
| :--- | :--- | ---: | ---: | :--- | :--- |
| AutoDrive | `steering_oscillation_and_road_departure` | 7 | 1 | 526, 486, 396, 580, 168, 558, 551 | Steered axles and loaders oscillate off the road, cut corners or jump to nearby routes |
| AutoDrive | `savegame_route_and_settings_persistence` | 8 | 0 | 208, 169, 160, 154, 211, 345, 59, 431 | Saves crash on load; settings, routes and parking state are lost on save |
| AutoDrive | `load_and_unload_point_handling` | 10 | 5 | 15, 165, 415, 490, 492, 501, 618, 620, 97, 6 | Load and unload points at silos, conveyors and triggers are missed; second trailers stay empty |
| AutoDrive | `pallet_and_autoload_integration` | 7 | 2 | 522, 316, 430, 108, 550, 274, 605 | Pallet, log and autoload trailer cycles fail to pick up or deliver |
| AutoDrive | `combine_unload_coordination` | 9 | 3 | 509, 315, 142, 48, 472, 609, 562, 95, 190 | Unloaders lack pipe offsets and dismissal, and miss new harvesters and forage choppers |
| AutoDrive | `cp_interop_handoff` | 6 | 3 | 65, 89, 607, 528, 564, 592 | Handover between the two mods and the built-in helper stalls at refill points |
| AutoDrive | `collision_and_obstacle_awareness` | 6 | 2 | 299, 570, 565, 414, 525, 37 | Trucks miss vehicles, pedestrians, traffic lights and bridge clearance |
| AutoDrive | `path_finding_and_route_calculation` | 6 | 3 | 239, 617, 566, 616, 326, 261 | Route calculation is slow or fails, with no rerouting or crop-aware field paths |
| AutoDrive | `patch_breakage_and_maintenance_gaps` | 10 | 2 | 374, 287, 289, 245, 285, 467, 555, 578, 581, 584 | Game patches break detection and waypoints; Lua errors on dedicated servers |
| AutoDrive | `route_editor_usability` | 8 | 4 | 574, 27, 101, 543, 279, 621, 192, 563 | Route editing lacks curves, waypoint moves, folders and documentation |
| AutoDrive | `speed_limits_and_waypoint_attributes` | 6 | 1 | 173, 195, 469, 573, 556, 568 | Repeated requests for speed limits and stop flags on waypoints |
| AutoDrive | `parking_and_service` | 7 | 5 | 119, 324, 503, 561, 333, 554, 229 | Parking drops implements; refuel, repair and recharge at chosen places are missing |
| Courseplay | `freezes_and_frame_drops` | 9 | 2 | 1032, 621, 871, 761, 798, 62, 374, 1275, 1357 | The game stalls or freezes while courses are computed on large fields |
| Courseplay | `savegame_and_session_load` | 8 | 0 | 896, 438, 448, 458, 227, 360, 541, 629 | Courses fail to persist; saves hang on load; clients cannot rejoin while a helper runs |
| Courseplay | `field_detection` | 8 | 4 | 534, 1020, 1127, 1291, 1143, 639, 1346, 1335 | Custom, large, vine and plantation fields are missed or traced wrongly |
| Courseplay | `course_generation_geometry` | 9 | 6 | 44, 1156, 685, 1136, 41, 1264, 1313, 1323, 1324 | Courses mishandle islands, obstacles, headland order and row ends |
| Courseplay | `harvester_unloader_coordination` | 10 | 7 | 555, 240, 940, 40, 874, 1162, 51, 1236, 1035, 1342 | Unloaders block each other, find no path, or leave the harvester waiting |
| Courseplay | `turns_and_boundary_adherence` | 9 | 5 | 109, 1070, 1219, 45, 53, 883, 1209, 1311, 737 | Vehicles leave the course, turn the wrong way or overshoot field edges |
| Courseplay | `bales_and_wrapping` | 7 | 4 | 71, 804, 506, 396, 1044, 1244, 977 | Bale collection and wrapping misdetect bales or leave the field |
| Courseplay | `silo_and_loader_work` | 7 | 3 | 37, 858, 907, 1250, 1317, 941, 1351 | Bunker silo and loader jobs find no transport or dump material on the ground |
| Courseplay | `implement_specific_handling` | 11 | 8 | 266, 818, 258, 1029, 932, 1349, 1128, 1186, 1341, 1049, 1343 | Specific implements are folded, filled or raised wrongly, leaving gaps or stops |
| Courseplay | `mod_conflicts_and_lua_errors` | 11 | 5 | 479, 684, 889, 635, 876, 1319, 1296, 1368, 1345, 1364, 1332 | Script errors and log spam follow game patches or other mods |
| Courseplay | `speed_and_settings` | 5 | 4 | 47, 756, 913, 1192, 784 | Per-vehicle speeds reset; users want clearer, global or typed settings |
| Courseplay | `service_handoff_and_autostart` | 7 | 6 | 692, 52, 324, 36, 1333, 781, 1373 | Handover, refuelling, repair and resume after restart break between mods |

Release cadence, from the receipts: AutoDrive tagged 8 releases from
2024-12-25 to 2026-10-05 (0.38 per month), with a gap from 2025-04-18 to
2025-12-03. Courseplay tagged 27 releases from 2024-12-22 to 2025-12-14 (2.3
per month) and none after that, while issues kept arriving.

## Unresolved

- Five comparison classes are not compared and two are partial (see
  [Comparison classes](#comparison-classes)). Until they are, the audit is not
  the reuse gate for any module.
- No candidate test suite was run. The receipts record each test command as
  `not run`; `plurano/cistula` moves to `reuse` only after its suite passes at
  the pinned commit, recorded in its receipt.
- `plurano/cistula` is alpha (0.1.0). Before a tool imports it, fae needs an
  exact version pin with a hash in a lock file (HISS-11) and an install step,
  because the tools run today as `python3 -I` on the standard library alone.
- `vidiko/alveus` is `unknown`: it has no framework code yet, and its
  attestation checker would need its template and policy read before any
  reuse.
- One held-back public receipt is `unknown`.
- Every receipt was written by one session with no independent second review;
  the `reviewer` field says so.

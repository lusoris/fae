# 94 — Community adapter and release refinement

Refines 16/20/26/35/38/88/91; no new canonical owner or frozen API. These are proposed interface obligations; reuse existing operation/capability schema rather than a second machine manifest.

## Submission and support envelope (draft fields, not new authoritative schema)

| Field group | Required meaning |
|---|---|
| identity | namespaced provider ID, artifact digest, exact version, license/provenance, author-maintained contact optional |
| scope | FS build, map revision, mod/DLC digests, platform/session, feature set and machine configuration |
| references | operation IDs from canonical catalog, capability manifest and provider contract version |
| effects | reader/writer/delegated authority, resource key, unsupported modes, conflict/dependency claims |
| evidence | declared vs observed vs tested, scenario hash, fixture provenance, expected/observed postconditions, test receipt scope |
| privacy | local by default, redaction preview, explicit upload authorization separate from install |
| lifecycle | compatibility policy, migration needs, retirement notice, failure/fallback and responsible maintainer |

Admission is staged: discovered -> schema-checked -> semantically reviewed -> configuration-matched -> observed -> operation-tested. Evidence remains per capability, not per author. Conflicting, stale, unknown and retired are explicit non-promoted states. Data admission never grants execution. Trust review and native authority recheck remain separate. Community receipts can support reproduction but do not imply official validation. Read-only/manual/guided fallback is separately probed; no invisible shortcuts. Machine-specific changes remain at provider boundary. Preserve semantic version and content digest separately; user can pin known compatible versions offline. Optional signed registry mirror is a convenience, not an authority or requirement.

## Release protocol (conceptual states)

1. Candidate: build exact artifact; check scoped dependencies and assets; produce notices, SBOM, provenance, release notes, interface diffs and test evidence. No production release on skipped required gate.
2. Stage: inspect local compatibility; resolve mandatory and optional providers; validate source/target save format; require operator review; never silently update game mods. Existing local artifact untouched.
3. Checkpoint: quiesce FAE, invalidate leases, observe native save/checkpoint and retain exact snapshot set with digest, compatible artifacts and restore instructions. If no consistent checkpoint available, refuse automatic migration.
4. Trial: migrate a copy; validate stable IDs, quantities, permissions, journal state, references, unsupported fields; dry-run and replay; compare baseline and target; native test mandatory for game-save changes. No destructive conversion on install.
5. Activate: explicit approval, restart appropriate processes, observe actual identities and state, reacquire control authority only after reconciliation. No replay of committed effects.
6. Refuse/recover: on unknown outcome stop new autonomous effects, keep evidence; restore prior consistent set only with consent and verified availability; do not overwrite later user edits or pretend irreversible external changes can be undone.

Optional companion updater must use reviewed ecosystem mechanism and trust scope; signed files alone insufficient. Remote anti-rollback must distinguish user-approved local recovery from hostile update feed. Offline operation never waits for network; outdated or unverifiable release status is displayed. No self-update of the native game or unrelated mods. No claim that separate FS25 and FAE files can be made one atomic transaction.

## Test selection

M18 governs shared CI through Horistes/Praetor. FAE owns domain fixtures only. Derive feasible combination space from installed evidence, including unknown as explicit status. Use ACTS or qualified generator for t-way cover; independently measure feasible tuple coverage. Mandatory cases: authority and no-sidecar fallback, conflict refusal, physical postconditions, migration/reload, multiplayer preemption/reconnect, data integrity, malicious input rejection, release rollback and accessibility. Negative combinations are separately exercised, not just pruned. Prior failures always targeted. Impact-based test selection may optimize only complete known edges; unknowns widen tests. Scope receipts include engine build and content IDs, toolchain and policy, not version label alone. Never equate static coverage, completed test, passing behavior and supported feature.

## Ownership and release stages

M14 native provider boundary; M01/M02 common identities/observations; M09 authority; M10 operation state; M17 user projection/Studio; M18 qualification, CI and contribution lifecycle. Existing definitions authoritative. Provisional vertical slices: read-only census, manual/GPS, single physical job, multi-vehicle coordination, then scoped optional domain capabilities. No dates or release promise. Public prerelease with equivalent free access only after appropriate license/native checks. No controller or repository writes in this phase.

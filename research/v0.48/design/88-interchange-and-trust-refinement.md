# 88 — Interchange and trust refinement

Proposed extension of 41 and 79/85. No new canonical module or independent identity, evidence, ledger or planner service. No physical actuator support authorized by this document.

| Surface | Candidate contract | Canonical owner |
|---|---|---|
| Exchange envelope | source, schema/version, namespace, dataset/record ID, digest, time/basis, units, quality, license/use restrictions, provenance | M01 |
| Import map | raw immutable reference, field transform, mapping status, uncertainty, unknown fields, explicit user review and destination | M01/M02; M16 real research |
| Grant and projection | authenticated subject, resource scope, purpose, recipient, field mask, grant revision, validity, local policy | M09; M10 lifecycle; M14 native role mapping |
| Native command | actor from connection, target/provider scope, epoch/lease, preconditions, replay ID, actual effect receipt | M10/M14; M06 journal |
| Scenario branch | source snapshot and immutable real scope; simulations/forecast/proposal marked, no observation writes | M15; M02 typed observed state |
| Read-side | minimum authorized projection and subscriptions; downgrade/revoke/invalidate pending export | M09/M10/M17 |
| Assistant | untrusted typed proposal; no direct external action; independently validate final action and arguments | M13/M09 |
| Evidence | reproducible fixture receipts, negative outcomes, dependency provenance | M18, existing cross-project candidates |

### Import lifecycle

Acquire with explicit local owner authority -> quarantine/limit -> parse without active content -> validate schema and source metadata -> map units/coordinates/time/basis with loss report -> preview -> approved scope-specific apply or keep as shadow -> reconcile observed effects. Never infer actual FS25 inventory from an imported external file or modify a real observation based on simulated state. Missing required semantics blocks downstream use, not manual play. Explicit unknown representation. Preserve raw and mapped values separately; no invented defaults, no unit loss silently absorbed. Canonical encoding only after independently verified conformance, bounded parsing, and key management decisions; hashes alone neither authenticate nor establish correctness.

### Export lifecycle

Construct requested data fields and destination/purpose -> identify authorized recipient and current grant -> intersect field scope, reject unknowns and forbidden destinations; partial projection only on explicit user choice -> show export manifest and omissions -> recheck grant at release -> commit through scoped sink, record receipt without secret data. If remote receipt is ambiguous, reconcile; no retry that duplicates transfer. Revocation stops future access, not a guarantee of recall. Redact secrets/personal data in diagnostics and snapshots. Public sharing default off, no external AI/training without distinct permission, no read-side role escalation. No public endpoint required for core operation.

### Operational trust model

Privileged same-process code and compromised host are outside planner guarantees. Native FAE entry points validate identity and scope, do not assume that native hook or server direction alone enforces authorization. Support provider-specific effects only when control can be enforced at the actual boundary. Use separate privileges for data readers, planners, effect adapters, review and optional remote services; localhost does not imply authority. Deny unknown operations in FAE, keep independent native manual play. Bounded queues, parse budgets, stale/duplicate rejection and failure isolation. No real control channel from FS25 or M15. Physical-machine safety remains an independently qualified system outside FAE game controls. No mandatory dependency changes.

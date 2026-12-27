# 115 — Scoped engineering and legal evidence contract (proposed)

Refines 41, 88, 91 and 97; does not create an independent regulatory or safety engine. FAE remains FS25-first; real-world physical execution excluded. The internal design rules below are not normative clauses.

| ID | Required record or behavior | Owner |
|---|---|---|
| ST-01 | Source identity includes issuing body, identifier, edition, language, publication, amendment, supersession, authoritative URI, retrieval date and access level. | M18 |
| ST-02 | Track jurisdiction hierarchy and actual applicable legal event/date separately from publication, retrieval, simulation date and current date. | M08/M18 |
| ST-03 | Source status is binding text, voluntary consensus standard, model code, adoption, draft, research or guidance; status cannot be inferred by name alone. | M18 |
| ST-04 | Context includes machine class/configuration, intended use, environment, role, lifecycle, event date, employment and jurisdiction; missing context is unresolved, not permission. | M01/M08/M09 |
| ST-05 | Distinguish `applicable`, `excluded`, `unresolved`; separately distinguish clause-review, compliance evidence, authorization and execution. Scope match is not compliance. | M08/M09/M18 |
| ST-06 | Keep explicit exclusions, referenced documents, national deviations, translations and transitional provisions. Source disagreement is an open issue. | M18 |
| ST-07 | Engineering-test reuse requires reviewed semantic equivalence, exact edition or justified equivalence, deviations, configuration, quantity/basis, method, environment, artifact identity and evidence validity. National source and legal claim records remain separate. | M09/M15/M18 |
| ST-08 | Distinct physical dimensions, conditions, uncertainty and applicability forbid blind max/min or numeric scoring. Route evidence to canonical quantity/model owners. | M01/M09/M15 |
| ST-09 | Change impact uses scoped dependencies, not broad deletion: edition, amendment, role, configuration and test-method changes invalidate affected claims pending review. | M10/M18 |
| ST-10 | No automated legal opinion, no conformity mark, no real machine control. Simulation or native-game evidence remains scoped to its backend. | M09/M10/M16/M18 |
| ST-11 | Use optional, user-selected realism rules and documented game capabilities, without claiming real-world compliance or restricting native manual play merely because a physical standard is unresolved. | M08/M14 |
| ST-12 | Acquire only required texts and evidence for an identified question; do not send the entire catalogue or unresolved jurisdiction matrix to Praetor as independent implementation tasks. | M18 / existing controller intake |

### Record model and boundaries

- `source`: original body, identifier, edition, status, language, dates, access level, URI, adoption/supersession relations, source evidence and open contradictions.
- `context`: jurisdiction (including subnational area), machine configuration, activity/role, lifecycle and relevant event date with evidence, environment, employer/workforce relation and explicit unknowns. Never assume a farm's virtual country identifies its real jurisdiction.
- `scope_review`: source/version, reviewed scope predicate or manual reviewer disposition, context digest, exclusions, candidate/applicable/excluded/unresolved, review authority, evidence and expiry. The research register does not contain machine-executable real laws.
- `engineering_requirement`: proposed internal invariant, physical mechanism, trace links to reviewed clause only once licensed/accessible, owner, test method and applicability. `test_evidence` identifies exact fixture, environment, measurement basis, artifact digest, test toolchain, configuration, results and validation class.
- `claim`: distinct from source and test; actual compliance/authorization external to FAE. Reuse a test only with a reviewed equivalence relation and no unresolved deviation. Do not duplicate a solver solely because a national standard adopts an existing mechanism. Do not erase independently applicable legal obligations because two tests are identical.

In the initial FS25 backend, the output is a research comparison and optional simulation restriction. It is neither a real legal rule selector nor a hardware safety function. Unknowns remain visible. No reliance on an LLM for deterministic scope checks; qualified humans own interpretations and external approval. Reuse existing authority, trust, lifecycle and evidence contracts; preserve independent verification.

# 127 — Shared mathematical kernel qualification contract (provisional)

A numerical kernel is a computational primitive, not an owner of a physical or native effect. The existing M01–M18 ownership and K01–K20 interfaces remain authoritative. Use typed adapter boundaries for state, action, clock, units, basis, disturbance, admissibility and objective. A model may compose several kernels. The contract is a review checklist, not an API freeze.

| Layer | Required evidence |
|---|---|
| Mathematical input | Domain, dimensional units, finite range, precision, topology, objective and ordering declared |
| Transition model | State sufficient for future feasibility and objective; all intermediate physical constraints modeled; explicit loss and external effects |
| Solver | Named algorithm and version, numerical tolerances, deterministic tie handling, resource budget and termination/status semantics |
| Candidate output | Exact scenario/model/authority revisions, solution or bound, infeasibility/timeout/unknown distinguished |
| Independent validation | Different calculation or reference; verify every constraint, physical feasibility and admissible resource use |
| Backend | Native capability/authority verified independently; commit-time checks, receipts and reconciliation |

### Finite-horizon candidate

For time layer t and sufficient state s, the Bellman recurrence is V(t,s) = min over feasible a of c(t,s,a) + V(t+1,T(t,s,a)). Infeasible terminal states have no finite label. The prototype instead propagates best labels forward on a DAG, preserving the full state and a lexicographic tie-break. This requires deterministic transitions for the chosen uncertainty reduction, additive costs, and a Markov state that retains all future-relevant information. Nonadditive risk measures require appropriate augmented state or a scenario formulation; uncertain future decisions require nonanticipativity and explicit observation timing. For dynamic arrivals, non-FIFO travel, coupled resources or continuous variables, compare alternatives and bounds, not a forced DP discretization. Approximate labels, state merging and rounding require separate error bounds and feasibility rechecks. No state-count or speed promise follows from the toy experiment.

### Qualification decision sequence

1. Identify the invariant and actual consumer pair, using the crosswalk and original sources. Separate common syntax from semantics.
2. Compare an existing implementation (including the user's shared projects) and the simplest independent baseline. Check source/release/license/feature/platform receipts and build constraints.
3. Establish reference and negative fixtures, including infeasible, timeout, degenerate, precision, intermediate-capacity and stale-state cases. Preserve independent oracles.
4. Measure native/user-relevant workloads, end-to-end overhead, memory, resource and energy costs; report exact hardware and quality bounds. Prefer the incumbent if superior.
5. Only after review, consolidate the shared kernel or retain independent implementations. Record why, owner, consumers, version, fallback, qualification limits and next revalidation trigger.

G01–G03 runtime and content prerequisites, G30 normative and G38 dependency qualification remain blockers. No authority promotion, dependency admission or implementation dispatch.

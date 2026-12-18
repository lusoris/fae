# 123 — Semantic consolidation and shared contracts

## Scope and outcome

This phase is a first semantic routing of the complete inherited catalogue, not implementation, formal equivalence analysis, research closure or a final architecture freeze. It uses existing discovery IDs, prior domain contracts, and existing M01–M18 ownership boundaries. The original registers are unchanged. No new source, operation, gap, gameplay, model-family or numerical-experiment IDs are introduced. No external research is represented as newly executed.

- `semantic-operation-crosswalk.json`: 394 rows, 16 proposed intent classes, 205 individually typed legacy parent links (146 related, 38 candidate decomposition, 21 candidate variant). No aliases approved, no authority or evidence inheritance. The classes describe primary intent rather than a complete operation specification; notably 32 compound/ambiguous entries remain for decomposition or scope review. Physical evidence acquisition may itself need a separately authorized operation. No candidate is admitted for execution.
- `semantic-model-ownership.json`: all 296 model-family entries from 24 model registers, normalized to M01–M18 review routes. 256 retain existing owner references after normalization; 40 generic or missing ownership entries receive provisional explicit routes (including the 13 forestry and nine motion rows). Multiple owners denote review/participating boundaries, not competing state writers. Original method alternatives, evidence and gates remain intact.
- `semantic-gap-routing.json`: all 186 existing reality gaps routed to their initial shared contract facet, retaining exact proposed treatment, evidence status and next experiment. Routing does not discharge any gap.
- `semantic-contract-index.json`: 20 shared contract facets (not new modules or work packages), 125 qualified model-register references and 11 independent state/provenance axes. The facets index prior contracts and expose opportunities for consolidation. The referenced model rows are examples of participation, not exhaustive dependencies; every model is separately covered by the owner crosswalk.
- `contracts/example-machine-resolved.json`: illustrative draft example refers to actual discovery IDs `road_drive` and `unload_bulk` instead of ambiguous names. The old schema and example are retained. Choosing these two examples is not a semantic migration rule for existing records; an actual ambiguous input still needs explicit resolution. Neither example establishes capability support.

## Examples of consolidation vs intentional separation

| Existing topics | Share | Keep independent |
|---|---|---|
| Tractor, truck, rail, marine, articulated manipulators | Scoped geometry/trajectory proposal interface | Mode-specific dynamics, movement constraints, contact, independent clearance proof |
| Fieldwork, snow clearing, mowing, earthwork | Work intent, coverage and actual-effect evidence | Raster/arc/volume measurement semantics, work-quality criteria |
| Bulk grain, pallets, forestry, fish | Transfer/lineage evidence and reconciliation | Wet/dry mass, volume, object identity, live-cohort and conversion semantics |
| Fleet dispatch, charging, docks, hydraulic availability | Typed resource reservations | Flow/power/energy/capacity models and units; reservation does not grant control |
| Native production, biology, industry | Model-provider and observation contracts | Distinct equations and scope; only one qualified effect owner |
| Player claim, lease, command, delivery, settlement | Correlation IDs and versioned evidence envelope | Separate lifecycle, authority and actual effect |
| Farm/real-world twin, headless simulation | Scenario and snapshot references | Real observations vs synthetic facts, actual safety authority |

Examples of misleading parent links: `snow_salt_service` / `rescue_service` (related services, not variants), `bale_grasp_and_release` / `low_loader` (grasp vs transport), `clear_stump_physically` / `fell_individual_tree` (distinct irreversible effects), `inspect_asset` / `repair` (observation vs mutation), `juvenile_fish_delivery` / `fish_feed` (living cohort vs feed), `sell_juvenile_fish_boxes` / `market_delivery` (settlement vs physical transport). The relation crosswalk explicitly refuses automatic inheritance. Legacy names and parent values are kept for traceability.

## Verification and boundaries

Use `python3 tooling/validate_semantic_crosswalk.py` from the archive root. It compares the new routes against original registers, checks complete/unique coverage, references and no evidence or authority promotion; it does not prove that subjective semantic labels are correct. The checked-in static result records the actual audit and mutation-screen results, separately from the 33 previously replayed numerical references. Python jsonschema validation of the two illustrative manifests is an additional local check only; jsonschema is not admitted as a mandatory project dependency. The baseline artifact and all inherited numerical references are retained; no new runtime or mathematical tests are claimed here.

The five evidence blockers and the unfulfilled two-pass discovery closure condition remain open. Semantic routes require review and qualification before the controller consumes any implementation plan. Next: mathematical algorithm and solver-family consolidation, benchmark/acceptance-gate deduplication, and explicit mapping to the existing P00–P17 work packages (not a second controller backlog).

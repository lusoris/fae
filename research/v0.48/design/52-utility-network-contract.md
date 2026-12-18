# 52 — Utility networks and resource-service contract (proposal)

This extends 20 (operations/authority), 26 (domain providers), 29 (spatial contracts) and 48 (facility/map). No implementation or runtime API claim. The canonical architecture is provisional.

## A. Shared topology, distinct physics

A resource network is a versioned graph of typed ports, connections, stores, producers, consumers, converters and boundaries. Spatial position and geometry are referenced to world/terrain revisions. Use stable identities across restarts where backend supports them; rebuild ephemeral engine handles. Each port specifies carrier, direction, flow or power capacity with units, connection type, admissible quality, source/sink roles, ownership and supported operating modes. Connections are `observed_connected`, `declared`, `proposed`, `unavailable` or `unknown`; no flow on unverified connections by default. Graph edges include route/geometry, provider identity, revision, valid time, capacity interval, losses, and fault evidence. Mobile endpoints move; a hose, cable, charger or pipeline reservation includes both space and time. Geometry owns swept envelopes, world owns observations/topology, operations owns physical handover receipts, coordination owns reservations, planning owns optimization and domain providers supply constitutive predictions. Validation owns independent acceptance checks. Candidate subdivision into utilities may be reconsidered later.

Three execution classifications are mandatory:

1. physical mobile transport (vehicle carries material/energy storage through world, then actual service);
2. physical connected transport/service (a real modeled flow path or authorized game action with verified endpoints, duration and quantity);
3. native abstract service or convenience (native paid water, distribution, revenue credit, non-physical loading), separately visible and never substituted silently. Decorative assets and unknown provider behavior have no execution capability until proven.

Do not hardcode allowed crops, materials, battery chemistry, machinery, location, voltages, pressures or fill types. Backend-specific identifiers map to typed units only when supported. Distinguish delivered volume vs dry/wet mass, energy vs power, electricity vs fuel, charge-unit vs kWh, and price vs measured flow. A `game_fill_unit` may be retained even if the displayed label claims physical units; unit conversion requires evidence and version. No conversion guessed from similar labels. Unknown is distinct from zero.

## B. Provider and effect ownership

Every authoritative field has exactly one active writer per installation/profile/scope: native engine, identified compatible mod or explicitly enabled FAE extension. Shadow model output remains forecast only. Rain input, animal water consumption, irrigation, soil moisture, energy revenue, charge consumption, gas generation, fuel conversion and thermal effects must be explicitly reconciled. Record writer precedence and permissions; unknown hooks/overlap → read-only with diagnostic; no double application or double income. A forecast provider may not change native state. Existing automatic water service remains legitimate Standard behavior; only replace when supported and approved. Pause and save/load must not replay elapsed operating time twice.

## C. Operation intent and execution

`UtilityRequest`: actor/farm, operation_id, resource/quantity/basis, source/sink endpoints, earliest/latest game time, requested rate/power range, quality constraints, mode (manual/assisted/cooperative/auto), topology revision, provider + permission context, reserve policies and verification predicate.

`UtilityPlan`: immutable input revisions, scheduled connections, transporter poses and paths, occupied bays, required workers/tools, transfer intervals, source allocations, losses and conversions, planned storage trajectory, grid and pump capacity, scenario uncertainty, alternatives and explanatory cost. Plan is not command. Reserve inventory, network service and mobile space through shared reservation service, do not duplicate ledgers. Physical endpoint and state rechecked before start. Pending approval for construction, buying/selling, irreversible effects; never silently issue actual-world control.

`UtilityReceipt`: operation ID, epoch/sequence, provider/asset revisions, actual timestamps and units, observed source depletion, observed destination gain/consumption, explicitly modeled conversion/loss and residual/quality flag. Partial transfers create partial progress; no completion from animation, theoretical calculation or absence of error. In case of unknown readback do not invent receipts. Independent validation enforces conservative reserve and topology/authority checks and can reject proposed operation; local controller remains authoritative for fail/stop. Native abstract service receipt records native debit/observed benefit but does not fabricate pipe connections, transported quantities or measured kWh.

## D. Coupled planning

Strategic: facility/water/energy generation, pipe routing, storage/chargers and machine fleet alternatives. Seasonal: water budgets, crop choices and feed/manure demand. Operational: pump/charger commitments, shared throughput, human shifts and connection jobs. Local: native engine bounded controls, actual flow/readback. Keep units and clocks versioned. Solve discretized MILP/DP and graph flow as baselines; use pressure/AC/thermal/biological validation to screen relaxation, not certify it. Hard constraints before objective; no infeasible path disguised by a high penalty. Rolling horizon carries terminal water/storage and pending job obligations to avoid draining resources for artificial end-of-horizon savings. Account for charging/discharging efficiencies, uncertainty and outages. Real-world detailed design and hardware authority excluded.

## E. Example physical job graph — slurry hose

Survey source and target and inspect installed native capability → reserve compatible pump, hoses, tractor/applicator and field area → transport and position them → connect and verify endpoints → confirm native source/acceptor readiness and available material → commence validated native pumping and coordinated coverage → observe actual rate/stock/work area → replenish with human or autonomous tanker as needed → pause safely on disconnect, unknown topology or source depletion → stop using native mechanism, disconnect, collect hoses and return equipment → reconcile material/coverage receipts. In Standard a supported native direct transfer may instead be labeled abstract compatibility; not a substitute for this job graph. No physical real-world equipment procedure inferred.

## F. Example — electric fleet

Predict consumption interval from measured configuration and work conditions → reserve physical charging station or mobile charge trailer and access lane → ensure the energy provider can deliver power/energy in that window → player or autonomous vehicle performs service → verify actual charge state and energy accounting basis → resume or replan. Charging time and storage capacity differ; queue and peak demand can be binding. Pack swap must move actual supported pack objects if required by the backend. No unsupported actuator actions. Studio reads the same verified events and may follow utility jobs without controlling them.

## G. Failure and recovery

Topology changes, disconnect, no stock, unsupported material, unrecognized units, blocked bay, stale lease, native worker takeover, power loss, full tank, no water source, unknown pump state, time jump and mod removal invalidate relevant actions and projections. Freeze only affected operations where possible. Reconcile physical observations before retry; no blind compensating write or double charging. Missing readback → unknown status + manual assistance. Preserve user override and independent emergency stop. Real backend cannot be activated by a game preset. Keep all proposals and research estimates distinguishable from authoritative data. No certified safety claim.

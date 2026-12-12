# Phase XV validation and open evidence

All gates proposed except explicitly marked synthetic-reference results. No live FS25, actual warehouse, robot, imported real farm, full literature screening or standards validation. Retain v0.14 gates and final deduplication deferral.

| Gate | Evidence required | Status |
|---|---|---|
| I01 Native production clocks | Shared lines, costs, blocked output, pause and speed multipliers | Open |
| I02 Recipe discovery | Alternate ingredients, live animal input, unknown custom material, weather conditions | Open |
| I03 Storage representations | Physical/abstract/visual mapping, spawn/reload, partial withdrawal | Open |
| I04 Conveyor topology | Shared receiving capacity, loop, changed receiver, backpressure | Open |
| I05 Custody | No duplicate quantity/identity, observe external transfer, loss/conversion | Open |
| I06 Handling | Physical fork approach/pick/lift/place and verified support, no teleport | Open |
| I07 Manipulator compatibility | Crane, loader, telehandler, grapple and novel modded implement | Open |
| I08 Packing | Geometry, accessibility, vertical support, load-bearing, dynamic stability | Open |
| I09 Partial load | Axle/hitch constraints at all placements/removals; static counterexample test | Synthetic only |
| I10 Scheduling | Finite-buffer blocking; exact reference vs independent event simulation | Synthetic only |
| I11 Resource coordination | Forklift/truck/crane/rail/ship, actual capacities, human work | Open |
| I12 Material quality | Moisture, temperature, grade, compatible goods, loss and custody | Open |
| I13 Installed mod effects | Production Revamp/native/other mod hooks, save migration and ownership | Open |
| I14 License | No restricted code copied; get permission where required | Open |
| I15 Performance | p50/p95/p99 frame times, throughput, plan latency, intervention, scaled fleets | Open |
| T01 Branch isolation | Simulated state never becomes observed; immutable base, no hardware control | Synthetic only |
| T02 Map import | CRS/vertical datum/error report, scale, assets, rights, installed map validation | Open |
| T03 Observation validity | Consent, provenance, units/time, missing/stale/foreign scope, reconciliation | Open |
| T04 Forecast validation | Holdout farm/year/time, uncertainty coverage, scenario sensitivity, independent field outcomes | Open |
| T05 Plan export | Review-bound digest, stale source rejection, no hardware authority | Synthetic only |
| T06 Real-world transfer | Independent professional, legal and safety review; never game certification | Open |

Experiment: see industry_oracle.py and results. 120 seeded permutation flow-shop instances, compare all generated orderings using exact zero-buffer recurrence and independent integer-tick simulation. 5-job fixture includes transport as positive-duration stage; buffers explicit, physical details abstract. Static axle example uses invented limits and positions, checks intermediate placement and reverse-order removals. Twin test value-envelope only. None establishes security, physical safety, algorithm superiority vs mods or measured runtime speed.

Search ledger: broad web searches on FS25 warehouses, factory/conveyor/production and native source docs; targeted Production Revamp pinned tree and selected file review; literature queries for industrial forklift, pallet packing, axle reactions, blocking flexible job shop, container terminal coordination, chute physics, crane control, standards and digital twins; follow-up agricultural twin reviews, Hesse geodata and WOFOST assimilation. Selected relevant results retained with evidence notes. Not exhaustive: no systematic screening or full citation chaining, no new dataset downloads, no executable model or mod installs. Next dedicated screen specialty agriculture and environmental engineering, including crop protection, orchards, vineyards, greenhouses, ecological monitoring and further census. Twin research G37 proceeds later in depth; not on MVP critical path. Continue all remaining tracks. Do not finalize architecture until scope and evidence gates reviewed.

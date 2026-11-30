# Synthetic experiment results

Run `python experiments.py > results.json`. Standard library only. Three fixture families, 15 assertions passed. No external dataset or installed game used.

## Thermal
24 h two-node effective enclosure-air/product model; 8 t fictitious load, constant cp, ambient 28 C, capacity 22 kW, COP 2.5, 30 s explicit integration. Controller is numerical reference only. Compare 15 s refinement and two-hour outage; door heat pulse 5–5.5 h. Energy residual verifies arithmetic consistency, not real model fidelity. Final product 7.887375 C normal / 8.646167 C outage; electricity 142.675154 / 135.659731 kWh. Product degree-hours above an arbitrary 10 C reference 75.460673 / 86.559711, respectively. This is a synthetic descriptive indicator, NOT a commodity-specific safety or release threshold. Smaller electricity use during outage is not desirable by itself. Final product difference between time steps 0.000769 C; real capacity, COP, humidity, latent heat, radiation, stratification, variable ambient, packaging, product-specific properties and compressor controls are not calibrated. No biological model used.

## Genealogy
Input A splits; A1 mixes with B; transformed M1 splits into P1/P2, which ship to two retailers. A2 remains affected while unrelated C is excluded. Duplicate identical receipts ignored; conflicting same-ID receipt rejected. This fixture checks conservative graph reachability only, not quantities, recall legal duties, distributed identity or atomic transaction guarantees.

## Service dispatch
Four jobs available initially, two workers with different skills, deterministic one-dimensional travel and service times, shift caps, no uncertainty or restocking. Enumerate 46 feasible ordered allocations. Exact weighted completion objective 322 vs 573 for FCFS assigned by earliest finish; exact travel 12 vs 10 minutes. This is a counterexample to optimizing mileage or FCFS alone, not an average speedup, real fleet benchmark or reproduction of P43-S19. Extend to time-varying arrivals, travel networks, parts and tools, failure uncertainty, shifts and return trips with held-out traces.

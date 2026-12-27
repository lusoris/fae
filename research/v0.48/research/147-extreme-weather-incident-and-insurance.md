# 147 — Discovery F: extreme weather, spatial exposure, incident recovery and insurance

**Status:** targeted discovery; four material refinements, no saturation. FAE remains FS25-first; real-world work is reviewed research only. No actual weather data, field measurements, insurance quotation, real-world command or native runtime test.

## Existing coverage and non-duplication

S09 and S116 already cover weather providers; S132 emergency gameplay; S394 service recovery; S509 stormwater; S683 regional insurance history; S899/S901 reanalysis and calibrated forecasting; S1054/S1055 shared-risk resilience. Phase XLI already considered simultaneous link losses. The residual is a versioned hazard/exposure-to-service/settlement connection, not a separate planner or weather engine. See the four finding rows in `../registers/discovery-pass-f.json` for ownership and prior operation references.

## DF01 — Compound hazards

S1098 distinguishes concurrent, sequential, preconditioned and spatially compounded hazards. S1099 warns joint probabilities cannot generally be reconstructed from separate marginals. S1102 defines risk through exposure, vulnerability and coping capacity; S1103 is a taxonomy lead. Use forecast issue and validity times, ensemble member/world identities, source, scope and calibration; don't independently resample correlated forcings. Coupled heat/drought, rain/saturated soil, storm/outage and energy/water/biological reserve interactions need qualified physical models (G11/G14/G17/G19/G22). The exact reference considers binary hazard counts in 20 equiprobable fictional worlds. Equal marginals 1/2 and joint probabilities 0, 1/4, 1/2 imply expected joint-event loss 0, 5, 10 for artificial loss 20, with protective cost 5 and tie resolved toward inaction. Independence can over- or underestimate. No real forecast, safety threshold or risk decision inferred.

## DF02 — Spatial and temporal exposure

S1095–S1097 document native advertised weather effects, configurable disaster types, and a build-specific hail fix. Preserve player settings, provider precedence and effect ownership. Visual-only events, physical native damage and shadow losses are separate evidence classes. No shadow model may apply duplicate native damage. S1100 warns inundation-map boundaries depend on hydraulic assumptions; S1101 separates early estimates, delineation and grading. S1105 uses alert identity, status, references, area and time. S1104 motivates impact rather than weather alone. Importers retain reference system, resolution, observation or forecast class, extent/coverage/uncertainty, revisions, issued/effective/expiry time and actual/exercise context. Missing data and expiry do not establish a clear route. Test whole space-time occupation including waiting and changing hazards; real travel decisions remain independently reviewed, not authorized by this model.

## DF03 — Incident and service recovery

S1107 is a US example of resource typing and mutual aid, not global law or real emergency dispatch instructions. An incident is distinct from a warning and each affected asset's service status. Resource request, approved assignment, dispatch, observed receipt and return must remain distinct. After environmental damage, asset review must scope incident, asset, revision, criteria, observed evidence and reviewer authorization. Cancellation/expiry alone is not restoration. Reuse existing repair, verification, custody and authority state machines. No actual response instructions, rescue automation or clearance.

## DF04 — Damage, loss and settlement

S1106 distinguishes production damage, production loss and asset damage. Record the counterfactual baseline and time window; prevent overlaps when summing losses and recovery expense, and keep cash transfers independent. S1108 documents US area/index plans and possible individual losses without payments. S1109 documents crop-year-specific changes including an Annual Forage exception. Model basis risk and policy edition separately; no real eligibility or advice. Claim submission and payout are distinct, and stable receipt identities must reject duplicate effects; conflicting replays require reconciliation rather than reinterpretation of an already posted record. Existing commercial settlement owns monetary effects.

## References and limitations

New source rows S1095–S1109 in `10-sources.md`. Targeted official HTML/catalogue screening, not a systematic literature review or full normative conformance audit. No externally sourced data or executable mod imported. The synthetic script `../experiments/discovery_f_hazard_oracle.py` independently enumerates joint-event tables, all finite route completions, abstract receipt cases and fictional index/receipt combinations. It is not a weather, physical hazard, disaster-loss or actuarial model. Preserve independent references, use same-world scenarios, compare temporal scope and avoid promoting a successful toy model into a native capability. See contract and open gates. Five partial tracks remain unresolved; discovery closure 0/2. No new repository or controller task.

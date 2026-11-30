from pathlib import Path
import json
ROOT=Path(__file__).parent
# Screened public evidence; IDs local, canonical admission pending.
sources='''Pumps N' Hoses FS25|https://www.farming-simulator.com/newsArticle.php?news_id=707|official game description|Umbilicals, solid/liquid separation and configurable biogas; prior phases already cover this content, revision check only.
Basic Production-Pack|https://farming-simulator.com/mod.php?mod_id=338629&title=fs2025|ModHub author description|Compost, fertilizer, separation, water disposal and PF support claimed; test actual installed variant and effect owner.
Scaled Fertilizer Production|https://www.farming-simulator.com/mod.php?mod_id=364738&title=fs2025|ModHub author description|Game-area-equivalent fertilizer conversion; not measured chemical mass closure.
Compost Production Pack 1.3.0.0|https://www.farming-simulator.com/mod.php?mod_id=319065|ModHub author description|Map-dependency-specific PF support, compost and physical handling; verify map settings and variants.
LiquidManureDryer|https://farming-simulator.com/mod.php?mod_id=314309&title=fs2025|ModHub author description|Recipes, reversible storage and distribution; physical behavior unknown.
Fertilizer Production Pack|https://www.farming-simulator.com/mod.php?mod_id=325650&title=fs2025|ModHub author description|New fill types, configurable assets, transport and recipes; not real chemical formulas.
Multi Production Factory|https://farming-simulator.com/mod.php?mod_id=308351&title=fs2025|ModHub author description|Combined recipes, different quantity ratios and liquid trigger fixes.
Rain Fills Water Troughs|https://www.farming-simulator.com/mod.php?mod_id=367390&title=fs2025|ModHub author description|Rain intensity and outdoor trough fill; check ownership vs delivery and observe actual inflow; author prohibits reupload.
IEA Bioenergy Task 37 TR1508 Nutrient Recovery|https://task37.ieabioenergy.com/technical-reports/nutrient-recovery/|technical report landing page|Separation, membranes, concentration and nutrient recovery pathways; no calibrated efficiencies.
EC RENURE adoption 9 Feb 2026|https://environment.ec.europa.eu/news/fresh-measures-reduce-farmers-dependency-imported-fertilisers-2026-02-09_en|official summary|Policy context, not national authorization.
Commission Directive EU 2026/288|https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32026L0288|legal text|Conditional member-state permission, eligibility and restrictions; obtain current national implementation.
EU Regulation 2019/1009 consolidated 2024-07-03|https://eur-lex.europa.eu/eli/reg/2019/1009/2024-07-03/eng|dated consolidated legal text|Component material categories and eligible origins; edition snapshot, obtain latest and route-specific law.
Regulation EU 2020/741|https://eur-lex.europa.eu/eli/reg/2020/741/oj|legal text|Agricultural reclaimed water scope, risk plan and permit; not all water reuse.
Delegated Regulation EU 2024/1765|https://eur-lex.europa.eu/eli/reg_del/2024/1765/oj/eng|legal text|Risk management from wastewater origin through use, actors and barriers.
Directive EU 2024/3019|https://eur-lex.europa.eu/eli/dir/2024/3019/oj/eng|legal text|Urban wastewater and sludge/resource recovery framework; future delegated acts and national implementation distinct.
EU Waste Framework Directive consolidated 2025-10-16|https://eur-lex.europa.eu/legal-content/en/ALL/?uri=CELEX%3A02008L0098-20251016|dated consolidated legal text|Byproduct and end-of-waste distinct legal decisions; no automatic status transition.
WHO sanitation safety planning second edition|https://www.who.int/publications/i/item/9789240062887|official guide landing page|Health risk framework across sanitation systems, roles and monitoring; not treatment validation.
WHO wastewater use in agriculture vol 2|https://www.who.int/publications/i/item/9241546832|official guideline landing page|Exposure pathways for consumers, workers, communities; health-based context.
US EPA REUSExplorer|https://www.epa.gov/waterreuse/regulations-and-end-use-specifications-explorer-reusexplorer|official catalogue|State/end-use-specific summaries, dated Feb 2024 on page, not binding or guaranteed current.
USDA NRCS conservation practice 590|https://www.nrcs.usda.gov/resources/guides-and-instructions/nutrient-management-ac-590-conservation-practice-standard|official guidance landing page|Local field-office standards required for design, not universal nutrient limits.
Eawag process engineering projects|https://www.eawag.ch/en/department/eng/projects/|research project catalogue|Fertilizer recovery, wastewater reuse and micropollutant treatment; no project-level performance assumed.
WaterTAP NAWI overview|https://www.nawihub.org/knowledge/watertap/|official research tool description|Modular process, property and costing library; external reference candidate.
WaterTAP stable 1.8.0 unit models|https://watertap.readthedocs.io/en/stable/technical_reference/unit_models/index.html|software docs|Digestion, separation, electrochemical, membrane, costing-related units; pin exact revision before evaluation.
WaterTAP repository|https://github.com/watertap-org/watertap|public repository landing page|Candidate offline comparison tool; code/deps/license and user repo overlap not audited.
Lessmann et al 2023 nutrient recycling|https://doi.org/10.1016/j.jenvman.2023.117378|research abstract|Spatial optimization with nutrients and trace metals; confidential case data prevents assuming reproducibility.
Xu et al 2026 China nutrient redistribution|https://www.nature.com/articles/s44264-025-00120-x|research abstract|N/P constraints and emissions/transport tradeoffs; regional case not universal.
Resource Dynamo 2020|https://www.sciencedirect.com/science/article/pii/S0959652620308362|research abstract|GIS source/field matching; separate urban origin eligibility and spatial scale.
Nutrient and green energy transport Sweden|https://doi.org/10.1016/j.rcrx.2021.100049|research abstract|Facility location, transport and LCA across multiple resources; compare with separate objectives.
ReturN 2025|https://doi.org/10.1016/j.agsy.2025.104350|research abstract|N surplus/deficit redistribution, cost and CO2 per flow; candidate external oracle.
Shared watershed manure management|https://pubmed.ncbi.nlm.nih.gov/28135587/|research abstract|Storage, location, transport and P-loss risk; watershed boundary distinct from farm boundary.
Flanders nutrient recovery study 2026|https://pubmed.ncbi.nlm.nih.gov/41872500/|research abstract|Environmental externalities, processing and emissions trade-offs; case-specific.
International Eco-Industrial Parks Framework v2|https://documents.worldbank.org/en/publication/documents-reports/documentdetail/350851612561873572|official framework landing page|Cross-sector park criteria; no certification claimed.
Kalundborg Symbiosis resource streams|https://www.symbiosis.dk/en/okosystem-bag-kalundborg-symbiose/|operator case description|Physical water, energy and material exchanges; candidate topology not universal measured performance.
ISO 17225-1:2021|https://www.iso.org/standard/76087.html|public ISO scope|Solid biofuel origin and quality classes; licensed text required for acceptance values.
ISO 17225-4:2021|https://www.iso.org/standard/76091.html|public ISO scope|Graded wood chips, defined origins and production method; excludes hog fuel.
ISO 18134-1:2022|https://www.iso.org/standard/83191.html|public ISO scope|Moisture measurement and wet basis; volatile loss caveat.
ISO TC238 catalogue|https://www.iso.org/committee/554401/x/catalogue/|public ISO catalogue|Ash, calorific value, durability and moisture methods and revisions; check editions and licenses.
ISO 59020:2024|https://www.iso.org/standard/80650.html|public ISO scope|Circularity assessment boundary and indicators; revision underway, no full text review.
ISO/WD 59020|https://committee.iso.org/standard/94166.html|public draft metadata|Under development, not a current normative requirement.
EU Regulation 2024/1781|https://eur-lex.europa.eu/eli/reg/2024/1781/oj/eng|legal text|DPP interoperable identifier and role/access semantics, scope product-group specific; not universal organic material passport duty.
ISO 22095:2020 and amendment metadata|https://www.iso.org/standard/72532.html|public ISO scope|Chain of custody models; claims separate from underlying material properties.
ISO TC308 catalogue|https://www.iso.org/cms/live/live/en/sites/isoorg/contents/data/committee/62/66/6266669/x/catalogue/|public ISO catalogue|2026 mass balance/book and claim parts; revision of part 1 in committee draft.
ISO 22095-3:2026|https://www.iso.org/standard/84426.html|public ISO scope|Book and claim attribute accounting distinguished from physical flows.
ISO/CD 22095-1|https://www.iso.org/standard/95245.html|public draft metadata|Committee draft; not approved replacement or binding requirement.'''
candidates='''material|Observe composition sample|sample basis, method, time, uncertainty, represented batch|read only
material|Record component-specific partition|component identity, fraction, independent output mass, residual|observed transformation
material|Separate game recipe from physical mass balance|provider, revision, game unit and shadow mapping|read only
material|Reconcile split, aggregation, remix and reject stream|custody, balance, actual quantities|native observed receipts
quality|Register contaminant or unknown-quality state|measured bound, detection limit, lab provenance|read only
quality|Hold material pending qualification|lot, scope, evidence expiry, physical segregation|authorized native/manual
quality|Confirm independently authorized destination eligibility|jurisdiction, use, permitted material, evidence|advisory, no release by optimizer
quality|Record sampling/inspection operation|sample identity, custody, represented lot|manual/verified capability
process|Plan mechanical manure separation|capacity, inputs, fractions, losses, energy|advisory
process|Schedule concentrate and residual handling|distinct lot IDs, transfer paths and storage|native/manual verified
process|Plan evaporation/heat use alternative|temperature, availability, energy, residual|shadow/advisory
process|Compare nutrient recovery process trains|validated model domains, uncertainty, residual routes|shadow only
process|Record fouling or downtime state|observed service capacity and event|read only
process|Plan cleaning/maintenance slot|capacity, waste handling, resource reservations|advisory/authorized game service
water|Observe source and fit-for-purpose quality|quality fields, location, sample validity, provenance|read only
water|Register reuse destination requirements|use, eligibility, capacity, delivery and jurisdiction|advisory
water|Reserve segregated storage|quality class, volume, time, approved physical compartment|scoped reservation
water|Schedule reclamation service|native provider or validated extension, actual quantities|native/manual verified
water|Route eligible nonpotable water|validated path, capacity and actual grade|native/manual verified
water|Divert unknown or expired-quality water to hold|segregated capacity, approval, observable destination|authorized native/manual
water|Replan quality or capacity failure|independent backup, safe shortage and notification|advisory
water|Reconcile treatment and transfer losses|actual flow, reject, storage and boundary|observed receipt
nutrient|Observe element and plant-available pools|N/P/K basis, form, uncertainty and time|read only
nutrient|Match nutrient surplus and deficit spatially|independent caps, quality, access, time|advisory
nutrient|Plan seasonal redistribution/storage|weather, storage, permitted windows, demand|advisory
nutrient|Compare direct vs processed material routing|tonne-distance, energy, eligibility and costs|shadow/advisory
nutrient|Reconcile physical application and nutrient effect|native effect owner, area, observed basis|native observed receipt
biomass|Register biomass grade and origin|moisture basis, species/origin, ash, method, batch|read only
biomass|Plan drying and graded storage|moisture, energy, losses and capacity|shadow/advisory
biomass|Match compatible biomass demand|fuel grade, handling, transport and constraints|advisory
exchange|Register regional exchange offer|quantity, quality, delivery horizon and authority|explicit policy
exchange|Compare shared processing facility vs distributed|location, capacity, utilities, resilience, lifecycle cost|shadow/advisory
exchange|Reserve linked material and utility exchange|time, capacity, permission, independent receipts|scoped reservation
exchange|Reconcile multi-party exchange without double settlement|custody, stock, payment and claims IDs|native observed receipts
passport|Export lot material quality passport|version, provenance, role-based access, no false claim|authorized read/export
passport|Record physical vs attributed material claims|boundary, model, issuer, retirement and proof|read only/explicit policy
passport|Revoke expired or corrected quality claim|revision, issuer, downstream impact, retention|authorized issuer
metrics|Compare circularity and net resource burdens|boundary, denominator, uncertainty, no double credits|advisory'''
gates='''Installed ecosystem census|Enumerate selected mods/DLC and variants, fill/fruit types, recipes, capacity, rates, PF dependencies and permissions.|FS25 runtime
Native vs physical quantity basis|Observe same recipe with time settings, distribution, storage and multiple inputs; no invented physical composition.|runtime and fixture
Compost PF ownership|Vanilla/PF/compost map and unsupported combinations; one effect owner and measured coverage.|runtime compatibility
Rain and water delivery ownership|Rain auto-fill, tanker delivery and production use without duplicate effects, including full trough and reload.|runtime compatibility
Partition conservation|Per-component input/output/stock closure, losses, unknown and residual; reject missing fractions and incompatible units.|synthetic and lab data
Composition sample semantics|Wet/dry, volume/mass, detection limit, representative scope, timestamp, method, uncertainty, stale/unknown rejection.|measurement and data fixture
Contaminant propagation|Split/mix/reject must retain contaminant genealogy; no unknown release by optimizer.|fixture and independent qualification
Quality status separation|Separate measured, predicted, regulatory and receiver acceptance; denied/expired/unknown cannot become release.|policy fixture, qualified review
Process model calibration|Compare reduced model with independent WaterTAP/reference measurements for stated material range; no unsupported extrapolation.|offline and physical data
Energy and residual coupling|Treatment output, heat quality, power, residual capacity, cleaning and downtime accounted, no double energy recovery.|benchmark
Regional nutrient optimization|Exact small oracle vs nearest and heuristics; separate caps N/P/K, contaminants, availability, routes, horizon.|synthetic then site validation
Seasonal storage|Supply/demand mismatch, weather and constrained storage, loss and explicit unserved demand, no phantom supply.|scenario fixture
Jurisdiction policy|Version, legal scope, authority, national implementation and effective dates; no universal RENURE or water reuse limits.|qualified review
Water network quality|No cross-connection or forbidden outlet, only qualified sources; partial flow and per-grade storage.|sim runtime, real engineering review
Water allocation|Compare greedy and exact horizon planning with strict/flexible eligibility, unknown hold and mass closure.|synthetic then independent scenarios
Treatment quality failures|Source change, sample expiry, monitor failure, interruption, quarantine and independently qualified recovery.|fault injection and review
Biomass classification|Origin, particle size, moisture/ash and calorific basis; grade only from validated sample, no default LHV.|standards review and measurement
Drying and heat accounting|Dry mass, water, energy and emissions boundary closure; reject double heat credit.|reference and measurements
Industrial exchange|Multi-party storage, transport, shared facility, capacity and simultaneous utility commitments; physical handover evidence.|FS25 scenario and offline model
Exchange resilience|Common dependencies, interruption, backup and correlated supply shocks; no guarantee beyond scenarios.|scenario tests
Passport identity and provenance|Split/mix and corrected records, access controls, export/import, issuer, uncertainty and old version retention.|data fixtures
Claims vs physical flows|Mass-balance or book/claim attribution cannot generate physical stock; prevent double allocation/retirement.|ledger tests and scope review
Circularity metrics|Boundary, material fate and denominator explicit; report energy, cost, transport, risk and environmental trade-offs separately.|independent review
Player agency|Player can deliver, load, process or decline; native job reconciliation, handback and no imposed real-world rules in ordinary FS.|runtime and usability
Dependency/reuse|Pin licensed dependencies, compare existing user repos and external tools before new crates; no code import on metadata alone.|repository and license audit'''
def rows(s):return [line.split('|') for line in s.splitlines() if line.strip()]
S=[dict(id=f'P45-S{i:02}',title=t,url=u,evidence_type=e,scope=s,review_date='2026-11-30',canonical_match='unresolved') for i,(t,u,e,s) in enumerate(rows(sources),1)]
C=[dict(id=f'P45-C{i:02}',domain=d,operation=o,required_evidence=e,authority=a,canonical_match='unresolved',merge_status='candidate_refinement_or_operation') for i,(d,o,e,a) in enumerate(rows(candidates),1)]
G=[dict(id=f'P45-G{i:02}',gate=g,acceptance=a,evidence_required=e,status='proposed_not_closed') for i,(g,a,e) in enumerate(rows(gates),1)]
for name,data in [('sources',S),('candidates',C),('gates',G)]:
    assert len({x['id'] for x in data})==len(data)
    (ROOT/f'{name}.json').write_text(json.dumps(data,indent=2,sort_keys=True)+'\n')
print(len(S),len(C),len(G))

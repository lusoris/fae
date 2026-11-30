import json
from pathlib import Path
root=Path(__file__).parent

def dump(name, obj):
    (root/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False,sort_keys=True)+'\n')

sources=[
('Codex CXC 1-1969 General Principles of Food Hygiene','https://www.fao.org/fao-who-codexalimentarius/sh-proxy/pt/?lnk=1&url=https%253A%252F%252Fworkspace.fao.org%252Fsites%252Fcodex%252FStandards%252FCXC%2B1-1969%252FCXC_001e.pdf','public document index/snippet','2022 revision; HACCP framework, not legal applicability'),
('EU Regulation 178/2002 consolidated 2026-01-01','https://eur-lex.europa.eu/eli/reg/2002/178/2026-01-01/eng','public legal text','Art 18 tracing; Art 19 withdrawal; operator responsibilities'),
('EU Regulation 852/2004','https://eur-lex.europa.eu/eli/reg/2004/852','public legal text','Hygiene, cold chain and HACCP scope'),
('FDA Food Traceability Rule','https://www.fda.gov/food/food-safety-modernization-act-fsma/fsma-final-rule-requirements-additional-traceability-records-certain-foods','agency guidance','Defined list foods, covered actors and tracking events; deadlines not assessed'),
('Japan MHLW HACCP','https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/kenkou_iryou/shokuhin/haccp/index.html','agency guidance','Scope and activity exemptions'),
('GS1 EPCIS 2.0','https://ref.gs1.org/standards/epcis/2.0.0/','public standard excerpt','Event vs sensor observation timestamp; interoperability candidate'),
('ComBase','https://combase.errc.ars.usda.gov/','public research tool description','Microbial growth/inactivation data and models; no download'),
('ComBase Predictor help','https://combase.ars.usda.gov/Predictor_Help.aspx','public documentation','Dynamic temperature and model domain limits'),
('UC Davis postharvest cooling resources','https://postharvest.ucdavis.edu/publication-category/cooling','research index','Cooling delay, energy, forced air and precooling studies'),
('UC Davis Cantaloupe commodity facts','https://postharvest.ucdavis.edu/ar/produce-facts-sheets/cantaloupe','extension reference','Commodity-specific respiration, chilling injury, ethylene; data rights restricted'),
('UNECE ATP agreement status','https://unece.org/transport/road-transport/text-and-status-agreement','official index','2026-08-25 edition; international carriage scope'),
('UNECE ATP Handbook','https://unece.org/atp-handbook','official index','2026 interpretation, comments not binding'),
('FS25 ModHub Cold Storage','https://www.farming-simulator.com/mod.php?mod_id=372443&title=fs2025','author description','Pallet handling/storage; no refrigeration proof'),
('FS25 ModHub Lizard Dry Van Freezer Trailer','https://www.farming-simulator.com/mod.php?mod_id=343857&title=fs2025','author description','Freezer configuration; no physical refrigeration proof'),
('UNEP sustainable cold chains','https://www.unep.org/en/what-we-do/food-systems/food-loss-and-waste/sustainable-cold-chains','agency summary','Integrated energy, food loss and cold infrastructure'),
('NIOSH Simple Solutions Ergonomics for Farm Workers','https://www.cdc.gov/niosh/docs/2001-111/','agency publication page','Agricultural manual handling risk and engineering measures'),
('HSE Whole body vibration','https://www.hse.gov.uk/vibration/wbv/','agency guidance','Vehicle vibration/shocks and risk control; UK scope'),
('HSE agriculture manual handling','https://www.hse.gov.uk/agriculture/topics/manual-handling.htm','agency guidance','Task, load, person and environment, mechanical aids; not universal limit'),
('Yao et al. An index policy for routing agricultural machinery repairs','https://doi.org/10.1177/10591478261476256','paper abstract and public text','2026 stochastic regional service queues; no reproduction'),
('Zhang et al. Designing a robust sustainable service network for agricultural machinery maintenance','https://doi.org/10.1111/itor.13579','paper abstract','Location, districting, mileage, uncertain service load'),
('Review of Fault Diagnosis and Intelligent Operations and Maintenance for Agricultural Machinery','https://www.mdpi.com/1424-8220/26/17/5679','paper public sections','Seasonal parts, work orders, maintenance resources'),
('ISO 55001:2024','https://www.iso.org/standard/83054.html','catalogue scope','Asset management system requirements; licensed text not reviewed'),
('ISO TC251 catalogue','https://www.iso.org/committee/604321/x/catalogue/','catalogue','55012 competence and 55013 data guidance'),
('ISO 15686-5:2017','https://www.iso.org/standard/61148.html','catalogue scope','Lifecycle costing; confirmed 2024'),
('ISO 15686-1 edition 3','https://www.iso.org/standard/85830.html','catalogue scope','Under publication at review date; not final in-force claim'),
('ISO 15686-3 edition 2','https://www.iso.org/standard/85832.html','catalogue scope','Under publication at review date'),
('ISO/DIS 55002','https://www.iso.org/standard/88958.html','catalogue scope','Draft, enquiry; not published replacement'),
]
dump('sources.json',[dict(id=f'P43-S{i:02}',title=t,url=u,evidence_type=e,scope=s,review_date='2026-11-29',canonical_match='unresolved') for i,(t,u,e,s) in enumerate(sources,1)])
ops=[
('material','Observe/record product lot temperature and quality','read only','sensor, lot, time, unit, method'),('material','Receive and identify lot','native or manual evidence','custody, location, quantity, lot'),('material','Precool harvested lot','verified optional extension or physical process','product temperature, capacity and transfer'),('material','Wash, sort or grade lot','verified operation or advisory','input/output lineage, quantity and grade'),('material','Pack/repack/aggregate/disaggregate lot','verified physical operation','container membership and genealogy'),('material','Transform or mix lots','existing processing capability','inputs, outputs, conversion and loss'),('quality','Place batch on hold','explicit scoped policy','disposition, evidence, reason'),('quality','Review/release held batch','authorized manual review','verified evidence; no model release'),('quality','Trace and propose withdrawal','read-only proposal','descendant and custody closure'),('quality','Return/reconcile rejected goods','approved physical transport','receipt, actual state'),('quality','Dispose/divert rejected or surplus batch','approved physical operation','destination eligibility, no invented stock'),('cold_chain','Reserve cold-store chamber and setpoint policy','advisory or approved verified extension','product compatibility, thermal power'),('cold_chain','Precondition reefer and reserve dock power','advisory or verified extension','energy, capacity, actual connection'),('cold_chain','Transport refrigerated load','native motion; optional shadow thermal state','route, receipts, product exposure'),('cold_chain','Transfer goods between thermal zones','verified physical transfer','door and transit observations'),('cold_chain','Respond to outage or temperature deviation','proposal; verified operations only','hold, alternate storage, uncertainty'),('cold_chain','Schedule defrost and clean storage','verified optional extension or manual','availability and hygiene status'),('energy','Evaluate condenser heat recovery','advisory','temperature grade, duty, heat balance'),('ergonomics','Select mechanized handling alternative','offer not mandate','load, aid, access, human choice'),('ergonomics','Estimate work exposure and assess task layout','advisory','units, uncertainty, no inferred health'),('service','Dispatch mobile mechanic and parts','approved physical transport','skill, tools, ETA, shift'),('service','Inspect and diagnose asset condition','read/verified manual','fault evidence and confidence'),('service','Reserve substitute/rental/shared equipment','approval required','availability, capacity, contract'),('service','Execute repair or replacement','native/manual or qualified process','asset condition, parts, isolation/authorization'),('service','Verify return to service','authorized verification','test evidence, disposition'),('lifecycle','Evaluate retrofit, replacement or retirement','advisory','common service level, horizon, cost and uncertainty'),('lifecycle','Disassemble or recover approved components','approved physical process','identity and material genealogy'),('lifecycle','Commission/refurbish asset','verified process','configuration, qualification and acceptance'),]
dump('candidates.json',[dict(id=f'P43-C{i:02}',domain=d,operation=o,authority=a,required_evidence=e,merge_status='candidate_refinement_or_operation',canonical_match='unresolved') for i,(d,o,a,e) in enumerate(ops,1)])
gates=[
('Lot split/merge lineage','Two inputs split and mix; transitive recall finds all known descendants and shipped receipts; unrelated lots unaffected. Unknown segregation yields conservative hold.','synthetic plus FS25 observations'),
('Receipt idempotency and correction','Replay duplicate/late/out-of-order receipts; no mass or custody duplication; corrections preserve audit trail.','runtime fault injection'),
('Mass basis','Mix, convert, dry, package and reject with explicit units; accounted balance or unknown residual; no teleport or virtual stock.','game and independent fixture'),
('Disposition and authority','Hold/release/withdrawal independent of physical location; no release by forecast or unauthorized user; never send real notifications in sim.','authorization and runtime tests'),
('Regulatory scoping','Separate jurisdiction, commodity, actor, operation and effective edition; unknown applicability unresolved.','qualified legal and food safety review'),
('Exchange semantics','EPCIS mapping preserves lot/aggregation, business and observed times, correction, sensor source and uncertainty.','schema and interoperability tests'),
('Model admissibility','Out-of-range product, organism, temperature, pH, water activity, missing or miscalibrated sensor reject prediction; never certify safety.','held-out food-specific data and qualified validation'),
('Cold-store/reefer census','Inspect actual mod version/config; storage/door/trigger/power/time behavior, persistence, multiplayer; visual asset never proof of thermal model.','installed FS25'),
('Thermal energy closure','Air/product/enclosure temperatures and thermal vs electric power; residual and timestep convergence; freezing/latent effects separate.','reference model and calibrated physical data'),
('Outage and quality','Door event, outage, ambient shift, overload and delayed arrival; nonzero product lag; unknown state not fresh or safe.','synthetic then measured data'),
('Co-loading','Reject incompatible thermal, humidity, atmosphere and hygiene requirements; inventory physically assigned.','qualified commodity dataset'),
('Dispatch comparisons','FIFO/FEFO/route baselines vs joint plan with common observations and service constraints; cost, energy, wait, lost quality and false acceptance.','held-out scenarios'),
('Heat recovery','Separate thermal duty from electricity and usable condenser heat; no heat credit beyond simultaneous compatible demand.','energy balance fixture'),
('Ergonomic evidence','Distinguish simulated exposure from measured physical weighted vibration, grip, reach, posture, duration and conditions; no health inference.','qualified human factors evaluation'),
('Player freedom','Manual claim, guidance, no forced shift or rest, controls handover and no duplicate work; native effect authoritative.','FS25 input devices and multiplayer'),
('Service dispatch','Skill, parts, tool, travel and shift constraints; exact small oracle and disruption; compare weighted downtime/FCFS/nearest.','synthetic then held-out traces'),
('Repair authorization','Only verified effect; no virtual repair or unsafe autonomous service; component history and return-to-service evidence.','runtime and qualified real process'),
('Lifecycle accounting','Common duty/horizon, nominal vs real costs, discount, failure and salvage sensitivity; no double-count emissions/energy; approval gate.','independent spreadsheet/model reference'),
('Dependency and data rights','No redistributed commodity dataset, standards, proprietary mod or model without verified terms; external qualification separately.','license and build audit'),
('Merge and discovery','Match all staged IDs to v0.42; preserve original IDs and evidence; no saturation or closure claim until required passes.','actual parent archive'),
]
dump('gates.json',[dict(id=f'P43-G{i:02}',gate=g,acceptance=a,evidence_required=e,status='proposed_not_closed') for i,(g,a,e) in enumerate(gates,1)])

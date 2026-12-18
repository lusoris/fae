# 06 — Real-world transfer, safety and interoperability

## What can transfer

The most portable layers are field/road geometry, task contracts, scheduling, resource allocation, inventory, agronomic models, capability descriptions, simulation scenarios and diagnostic reasoning. Real perception, localization, dynamics, actuator interfaces, safety functions and operating permissions are distinct engineering projects. No game-only benchmark is evidence of physical safety. FS25 ground truth must not leak into perception tests. Treat it as a low-cost experimentation backend, not a validated digital twin of specific real equipment.

## Standards and regulation map (initial public-source inventory)

| Reference | Relevance | Status / next action |
|---|---|---|
| ISO 18497-1:2024 | Agricultural automation design principles | Public abstract checked [S22]; obtain full edition, identify applicability |
| ISO 18497-2:2024 | Obstacle protective systems | Public abstract checked [S23]; obstacle detection and protection requirements |
| ISO 18497-3:2024 | Autonomous operating zones | Public abstract checked [S24]; containment, boundaries and zone design |
| ISO 18497-4:2024 | Verification and validation | Public abstract checked [S25]; traceable safety evidence |
| ISO 25119 series | Safety-related control systems for agricultural/forestry machines | Part 1 public abstract checked [S26]; confirm all parts/amendments and machine scope |
| ISO 12100 / ISO 13849 / IEC 62061 | General risk assessment and machinery functional safety | Candidate standards; applicability and editions require specialist review; avoid stacking incompatible requirements |
| ISO 11783 / ISOBUS and AEF | Tractor/implement communications and interoperability | AEF functionality and TIM documentation checked [S21]; full standard and certification scope pending |
| ISO 10975 / ISO 5697 / ISO 4254 series | Guidance, braking and machine-specific safety research candidates | Confirm exact current scope/edition and applicability; not a compliance claim |
| EU Regulation 2023/1230 | Machinery and autonomous mobile machinery | Consolidated legal text [S27]; generally applicable from 20 Jan 2027, with exceptions; verify tractor, implement, software and retrofit classification separately |
| EU 167/2013; national road rules | Agricultural and forestry vehicle type approval, road operation | Candidate legal mapping; public-road autonomy explicitly excluded from ISO 18497-1/-2 scope; no road deployment planned |
| EU AI Act; cybersecurity and data rules | AI product/safety component classification, cybersecurity, data and privacy | Applicability requires specialist assessment; avoid treating all software as automatically high risk or exempt |
| ISO 11898 / SAE J1939; OPC UA, ROS 2 | Interfaces and communications candidates | Verify actual machine access and license; no bus injection or unsupported actuator control |

Global inventory to expand: national adoptions and deviations of ISO standards (DIN EN ISO, ANSI/ASABE, BSI, JIS, AS/NZS, GB/T and other regional standards); machine-specific agricultural and forestry standards; Japan MAFF agricultural robot safety guidance (March 2026 revision verified [S32], full requirements pending); Australian agricultural autonomous machinery guidance; US OSHA and state-specific requirements; Canadian, Brazilian, Chinese, Indian and other national machinery/road rules. Search official regulators and standards bodies, record jurisdiction, edition, effective dates, scope, legal status, deviations and cross-references. Do not automatically take the numerically strictest requirement: different operating contexts and verification methods can be incompatible. Obtain licensed standards, deduplicate requirement IDs and maintain a versioned applicability matrix. This global sweep is not complete.

## Safety boundary and operating design domain (ODD)

First real-world research scope: read-only telemetry and offline planning, then supervised low-energy test platform in a controlled private area after independent assessment. Restrict scope by machine, terrain, weather, speed, slope, visibility, bystander presence, connectivity, sensor availability, supervision and permitted operation. Forestry, lifting loads, public roads, chemicals and large machinery require separate risk assessment and machine-specific standards; exclude from early physical trials.

Hazards include uncontrolled motion, collisions, unexpected startup, rollover, crushing, entanglement, dropped loads, actuator failures, degraded perception/localization, stale instructions, communication loss and inconsistent configuration. Establish traceable hazard analysis, safety requirements, independent hardware safety controller, appropriate verified stopping/protective devices, operating zone controls, supervised recovery and validation by qualified specialists. Model uncertainty and failure explicitly. No physical actuator wiring, bypass instructions or deployment procedure is included in this research package.

Operational planner and safety-related controller must remain separate. LLM, online-learning component, dashboard, cloud, and external fleet scheduler are never the sole protective function. Loss of communication does not require waiting for an LLM or remote operator. A validated physical system must achieve the required safe state locally. Use authorized machine interfaces; ISOBUS/TIM supports only negotiated functions and conformant combinations, not arbitrary universal actuation [S21]. Do not defeat manufacturer safeguards or certification checks.

## Transfer ladder (gates, not calendar commitments)

1. Pure geometry, scheduling and simulated event replay; deterministic fixtures and invariants.
2. FS25 software-in-the-loop; compare behavior against base-game/AD/CP; model gap register.
3. Independent headless robot simulation with explicit sensor uncertainty, Gazebo ROS 2 [S19], Chrono terramechanics [S18] for selected scenarios.
4. Recorded real sensor and farm data; advisory plans only, compare against operator logs.
5. Hardware-in-the-loop on a safe test bench with approved interfaces, hazard analysis, independent safety review and verified failure behaviors.
6. Qualified supervised tests on controlled research platform only after domain-specific approval; progressive, documented evidence.
7. Any commercial/operational deployment requires separate conformity, validation, legal permissions and liability assessment. No automatic transition from simulation.

## Interoperability priorities

Investigate ISOXML/ISOBUS task data, AEF compatibility database, AgGateway ADAPT v2.0 [S31] (schema mapping and licensing to check), geospatial formats (GeoJSON/GPKG), coordinate references, NMEA/RTK GNSS and ROS 2 message/TF conventions. Store source provenance and units. AEF TIM [S21] and AgOpenGPS [S20] are relevant examples, not universal control interfaces. Use standard-supported operations and explicit access negotiation rather than reverse-engineering safety controls. Public, private and sensitive farm data separated; offline operation by default.

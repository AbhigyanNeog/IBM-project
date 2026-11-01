# Module 3: Local/Domain AI (Domain Fusion & Explainable Risk)

**Owner**: Neal Sebastian (Student 3 | Reg. No. 2462520)  
**Research Partnership Trial**: CHRIST University × MAH Quantum (NATO Commercial & Government Entity [8066Y])  
**Project**: Dual-Compliant, Air-Gapped Hierarchical AI System for Live Multi-Source Spatial Intelligence, Threat Assessment, and Human-Approved Operational Planning

---

## 1. Module Overview & Responsibilities

Module 3 operates at the **Domain level of the AI hierarchy**. Its primary responsibilities include:
1. **Spatiotemporally clustering Unit AI detections** (`UnitEvent` from Module 2) across heterogeneous camera/drone streams.
2. **Executing Provenance-Weighted Multi-Source Evidence Fusion**, integrating sensor health (`SourceHealth` from Module 1), exponential freshness decay, and multi-sensor corroboration bonuses.
3. **Decoupling Operational Risk from Evidential Confidence**, ensuring high-severity situations in sensitive operational zones (e.g. OpenStreetMap military/aeroway sectors) are escalated even under single-source or low-certainty conditions.
4. **Detecting and resolving evidential contradictions** (e.g. one camera/drone detects target, another reports clear ground) and penalizing false certainty.
5. **Synthesizing Explainable Justifications & Evidence Lineage Graphs**, cryptographically binding each alert to exact parent frame IDs, unit event IDs, and canonical SHA-256 evidence hashes.
6. **Managing Dynamic Alert Lifecycles & Expiry (TTL)**, automatically downgrading alerts if supporting drone/camera feeds disconnect or degrade.
7. **Publishing schema-compliant Domain Alerts** (`DomainAlert`) on NATS JetStream (`hev.v1.domain.alert`) or REST API for Central AI (Module 4) and God's Eye View (Module 5).

---

## 2. Standardized Module Interface Commands

| Requirement | Command / URL | Description |
| :--- | :--- | :--- |
| **Local Start Command** | `python run_server.py --port 8003` or `uvicorn src.main:app --port 8003` | Starts the service, REST API, & NATS listener |
| **Health Endpoint** | `GET http://localhost:8003/health` | Returns `ServiceHealthPayload` (state, active alerts, datasets) |
| **Dataset Status** | `GET http://localhost:8003/datasets/status` | Reports presence, license, and paths for all 4 project datasets |
| **OSM Zones Query** | `GET http://localhost:8003/osm/zones` | Returns active OpenStreetMap Southern Zone geofences |
| **MOT17 Replay** | `POST http://localhost:8003/datasets/replay/mot17` | Ingests & fuses synthetic MOT17 benchmark sequences |
| **VisDrone Replay** | `POST http://localhost:8003/datasets/replay/visdrone` | Ingests & fuses synthetic VisDrone aerial sequences |
| **Contract Test Suite** | `py -m pytest tests/test_contracts.py -v` | Validates against frozen JSON Schemas |
| **Full Test Suite** | `py -m pytest tests/ -v` | Executes contract, pipeline, dropout, and dataset tests (16/16 pass) |
| **Ablation Benchmark** | `py benchmarks/run_ablation_study.py` | Runs comparative evaluation against baseline rule |
| **Interactive Demo** | `py run_demo.py` | End-to-end multi-dataset live interactive fusion demo |

---

## 3. Configured Project Datasets & Provenance

Module 3 has been configured and verified for the project's four core datasets:

```
+----------------------------------------------------------------------------------------------------------+
|                                    PROJECT DATASET INTEGRATION IN MODULE 3                               |
+------------------------------------+--------------------------+-------------------+----------------------+
| Dataset                            | Source / Subset          | Primary Role      | Module 3 Integration |
+------------------------------------+--------------------------+-------------------+----------------------+
| 1. MOT17 Ground Tracking Benchmark | MOT17.zip                | Multi-camera      | MOT17Adapter,        |
|                                    | MOT17Labels.zip          | pedestrian &      | Class Taxonomies,    |
|                                    |                          | vehicle tracking  | Spatiotemporal Match |
+------------------------------------+--------------------------+-------------------+----------------------+
| 2. VisDrone-DET                    | Task 1: Object Detection | Aerial drone      | VisDroneDETAdapter,  |
|                                    | - trainset (1.44 GB)     | vehicle/people    | 10-Class Taxonomy,   |
|                                    | - valset (0.07 GB)       | classification    | Altitude Coordinates |
+------------------------------------+--------------------------+-------------------+----------------------+
| 3. VisDrone-MOT                    | Task 4: Multi-Object Trk | Multi-drone       | VisDroneMOTAdapter,  |
|                                    | - trainset (7.53 GB)     | aerial tracking   | Cross-Drone Fusion,  |
|                                    | - valset (1.48 GB)       | sequences         | Dwell Threat Scoring |
+------------------------------------+--------------------------+-------------------+----------------------+
| 4. OpenStreetMap (Geofabrik)       | Southern Zone (.osm.pbf) | Geofence bounds,  | OSMResolver,         |
|                                    | Approximately 532 MB     | WGS-84 projection,| Haversine Geodesic,  |
|                                    | Regional OSM extract     | zone sensitivity  | Geofence Polygons    |
+------------------------------------+--------------------------+-------------------+----------------------+
```

### A. MOT17 Benchmark (`MOT17.zip`, `MOT17Labels.zip`)
- **Format**: `<frame>,<id>,<bb_left>,<bb_top>,<bb_width>,<bb_height>,<conf>,<class>,<visibility>`
- **Taxonomy**: Pedestrian, Person on bike, Car, Bicycle, Motorbike, Static person, Non-motorized vehicle.
- **Handling in Module 3**:
  - `MOT17Adapter` converts ground truth annotations and detections into standard `UnitEvent` envelopes with ground coordinates.
  - Cross-camera pedestrian clustering matches ground tracks across sensors with differing track IDs (`track-01` vs `track-02`) based on spatiotemporal windowing.

### B. VisDrone-DET & VisDrone-MOT
- **VisDrone-DET (Task 1)**: Aerial object detection across 10 categories (`pedestrian`, `people`, `bicycle`, `car`, `van`, `truck`, `tricycle`, `awning-tricycle`, `bus`, `motor`).
- **VisDrone-MOT (Task 4)**: Drone video multi-object tracking sequences: `<frame_index>,<target_id>,<bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>`.
- **Handling in Module 3**:
  - `VisDroneDETAdapter` and `VisDroneMOTAdapter` map VisDrone category IDs (1..10) to threat priors in `config.py`.
  - Vehicle classification taxonomy groups (`{"car", "van", "truck", "bus", "automobile"}`) enable cross-angle matching between overhead drone cameras and ground security cameras.
  - Risk Scorer incorporates elevated scrutiny for heavy transport (`truck`, `van`) detected by aerial reconnaissance in sensitive perimeters.

### C. OpenStreetMap (Geofabrik Southern Zone, `.osm.pbf`, ~532 MB)
- **Role**: Regional GIS extract covering southern India / Southern Zone defense and transit infrastructure.
- **Handling in Module 3**:
  - `OSMResolver` provides WGS-84 reference origin (`lat: 12.9716, lon: 77.5946`) and converts metric offsets to GPS coordinates.
  - Implements Haversine great-circle distance calculation (`haversine_distance_m`) to cluster multi-sensor observations using geodetic distance.
  - Defines operational geofence boundaries with sensitivity multipliers:
    - `OSM_MILITARY_RESTRICTED` (2.0× sensitivity multiplier)
    - `OSM_AEROWAY_SECURE` (1.9× sensitivity multiplier)
    - `OSM_GOVERNMENT_RESTRICTED` (1.8× sensitivity multiplier)
    - `OSM_PORT_INDUSTRIAL` (1.6× sensitivity multiplier)
    - `OSM_CRITICAL_INFRASTRUCTURE` (1.7× sensitivity multiplier)
    - `OSM_HIGHWAY_CORRIDOR` (1.1× sensitivity multiplier)
  - Supports loading `.osm.pbf` extract metadata or operating in standalone offline air-gapped mode using built-in high-fidelity geometries.

---

## 4. Data Flow & Interface Architecture

```
[Module 1: Ingestion]  ──(SourceHealth: hev.v1.source.health)──┐
                                                               ▼
[Module 2: Unit AI]    ──(UnitEvent:    hev.v1.unit.event)   ──► [MODULE 3: DOMAIN FUSION]
 (MOT17 / VisDrone)                                              │  • OSM Southern Zone Geofence Resolver
                                                                 │  • Cross-Domain Taxonomy Matcher
                                                                 │  • Provenance-Weighted Multi-Source Fusion
                                                                 │  • Decoupled Operational Risk Scorer
                                                                 │  • Dynamic TTL & Degradation Manager
                                                                 │
                                                                 ├──► [Module 4: Central AI]
                                                                 └──► [Module 5: God's Eye View]
                                                                      (DomainAlert: hev.v1.domain.alert)
```

---

## 5. Verification & Test Suite

Module 3 includes 16 automated tests validating contracts, pipelines, dropout, dataset adapters, and API endpoints:

```bash
# Run full test suite
py -m pytest tests/ -v
```

### Verified Test Cases:
1. `test_health_endpoint`: Standardized health schema and metrics.
2. `test_ingest_unit_event_api`: REST ingestion, clustering, and alert retrieval.
3. `test_domain_alert_schema_conformance`: JSON Schema validation for emitted alerts.
4. `test_envelope_schema_conformance`: JSON Schema validation for common envelopes.
5. `test_contradiction_handling`: Multi-source disagreement penalization.
6. `test_source_health_dropout_downgrade`: Graceful degradation upon sensor packet loss.
7. `test_alert_expiry`: Automatic TTL expiry pruning.
8. `test_mot17_adapter_parsing_and_event_generation`: MOT17 raw format parsing.
9. `test_mot17_multi_camera_pedestrian_fusion`: MOT17 multi-camera track agreement.
10. `test_visdrone_det_adapter_categories`: VisDrone 10-class taxonomy mapping.
11. `test_visdrone_aerial_multi_drone_fusion`: Cross-drone aerial vehicle fusion.
12. `test_osm_southern_zone_geodesic_and_geofencing`: Haversine & ray-casting geofence checks.
13. `test_cross_domain_aerial_ground_fusion`: Drone aerial + ground camera corroboration.
14. `test_api_dataset_endpoints`: Status, zones, and synthetic replay routes.
15. `test_multi_camera_agreement_pipeline`: End-to-end evidence hash calculation.
16. `test_evidence_hash_determinism`: Cryptographic determinism under input permutation.

---

## 6. Ablation Benchmark Evaluation

Module 3 provides an ablation benchmark comparing the proposed **Provenance-Weighted Fusion** against an unweighted **Arithmetic Baseline Rule**:

```bash
py benchmarks/run_ablation_study.py
```

### Comparative Results (140 Evaluation Samples):
| Metric | Baseline Rule | Proposed Provenance-Weighted Fusion |
| :--- | :--- | :--- |
| **Precision** | `0.6667` | **`1.0000`** (+33.3% improvement) |
| **Recall** | `1.0000` | **`1.0000`** (100% true threat capture) |
| **F1 Score** | `0.8000` | **`1.0000`** |
| **False Alert Rate (FAR)** | `0.5000` | **`0.0000`** (Zero false alerts under contradictions) |
| **Brier Calibration Score** | `0.3153` | **`0.2417`** (Significantly superior probability calibration) |
| **p50 Latency** | `0.03 ms` | **`0.04 ms`** (Negligible computational overhead) |
| **p95 Latency** | `0.04 ms` | **`0.06 ms`** (Sub-millisecond real-time performance) |

---

## 7. Air-Gap Security & Execution Mandate

In strict compliance with the **PS-1 Air-Gap Mandate**:
- Module 3 initiates **zero outbound network connections** at runtime.
- Missing raw dataset files never trigger external download attempts; adapters gracefully report presence status or operate via deterministic offline test fixtures.
- All cryptographic hashes (`model_hash`, `evidence_hash`) are calculated locally using standard SHA-256 routines.

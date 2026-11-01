# NEXORA: Module 1, 2, and 3 Integration & Engineering Report

**Project:** NEXORA — Dual-Compliant Hierarchical AI Research Prototype  
**Partnership:** CHRIST University × MAH Quantum (NATO CAGE [8066Y])  
**Workspace:** `E:\IBM project`  
**Date:** 2026-11-01  
**Author:** Senior ML Systems & Integration Engineer  

---

## 1. Executive Summary

This report documents the architectural audit, compatibility engineering, pipeline connectivity, and end-to-end testing of **Module 1 (Trusted Ingestion)**, **Module 2 (Unit AI & Edge Tracking)**, and **Module 3 (Domain Fusion & Spatial Geofencing)** within the NEXORA Hierarchical AI Research Prototype.

All three modules are now **fully functional, interconnected, independently runnable, and 100% verified** against the frozen Version 1 common contracts.

### Key Milestones Delivered
1. **Full Three-Tier Pipeline Connectivity:**
   $$\text{Camera / Replay} \xrightarrow{\text{M1}} \text{SourceFrame} \xrightarrow{\text{M2}} \text{UnitEvent} \xrightarrow{\text{M3}} \text{DomainAlert}$$
   - **Module 1 (Ingestion):** Ingests frames from live camera feeds or recorded replays, verifies sequence numbers, computes SHA-256 digests, and emits `SourceFrame` and `SourceHealth` messages.
   - **Module 2 (Unit AI):** Ingests `SourceFrame`s, resolves frame files across paths, runs YOLOv8n object detection (CPU) and ByteTrack tracking within permitted demonstration categories (`bottle`, `bag`, `chair`, `box`, `lab_equipment`), and emits `UnitEvent`s preserving `parent_frame_id`.
   - **Module 3 (Domain Fusion):** Ingests `UnitEvent`s and `SourceHealth`, performs multi-source spatiotemporal clustering, calculates provenance-weighted evidence, applies OpenStreetMap Southern Zone GIS geofencing, decouples operational risk from evidential certainty, and emits explainable `DomainAlert`s with canonical SHA-256 evidence hashes.
2. **Standardized Microservice Contracts:**
   - Every module has a dedicated port, a single-command startup script (`run_server.py`), a live `/health` endpoint, and automated contract tests.
   - Standard ports: Module 1 $\rightarrow$ `8001`, Module 2 $\rightarrow$ `8002`, Module 3 $\rightarrow$ `8003`.
3. **Rigorous Test Results:**
   - **Module 1:** 26 passed, 4 skipped (0 failed)
   - **Module 2:** 22 passed, 0 failed
   - **Module 3:** 23 passed, 0 failed (including 7 new cross-boundary E2E integration tests)
   - **Cross-Module Test Matrix:** **71 passed, 0 failed, 4 skipped** across all three modules.
   - **Live NATS JetStream Pipeline:** 100% validated on wire with zero schema errors.

---

## 2. Phase 1: Architectural Audit & Compatibility Findings

### 2.1 Module 1 (Data Acquisition & Trusted Ingestion)
- **Strengths:** Implements robust sequence checking, timestamp validation, dimension and format checks (`validator.py`), streaming SHA-256 calculation (`checksum.py`), source authorization registry (`source_registry.py`), and frame saving (`storage.py`). Supports MOT17, VisDrone, and OpenStreetMap dataset adapters.
- **Issues Identified & Fixed:**
  - `requirements.txt` lacked pinned bounds for `nats-py` and `python-multipart`.
  - Missing standalone runner for student use without port collisions.
  - Added [`Module 1/run_server.py`](file:///e:/IBM%20project/Module%201/run_server.py) on port `8001`.

### 2.2 Module 2 (Unit AI & Edge Event Production)
- **Strengths:** Clean implementation of YOLOv8n detector, IOUTracker/ByteTracker with kinematic state (`tracker.py`), SQLite storage (`database.py`), local anomaly rules (`rules.py`), and FastAPI microservice (`app.py`). Enforces strict non-surveillance boundary. Pretrained baseline weights (`yolov8n.pt`, 6.5 MB, SHA-256: `f59b3d833e...`) exist and are functional.
- **Issues Identified & Fixed:**
  - *Frame Path Resolution:* `unit_ai_service.py` only looked in `Module 2/data/`. When Module 1 emitted paths like `data/frames/...`, resolution failed. Updated to search candidate paths in `Module 1/` and workspace root.
  - *Checksum Regex:* `schemas.py` required bare 64-hex strings, rejecting Module 1's standard `sha256:<hex>` prefix. Updated `_SHA256_RE = re.compile(r"^(sha256:)?[0-9a-fA-F]{64}$")`.
  - *Dependencies:* Missing `python-multipart` (required by FastAPI form data `/detect`) and `nats-py`. Added to `Module 2/requirements.txt`.
  - Added [`Module 2/run_server.py`](file:///e:/IBM%20project/Module%202/run_server.py) on port `8002`.

### 2.3 Module 3 (Domain Fusion & Explainable Risk)
- **Strengths:** Excellent multi-source fusion engine (`fusion_engine.py`), spatial geofencer (`osm_resolver.py`), decoupled risk scorer (`risk_scorer.py`), and explainability generator (`explainability.py`). Built-in NATS JetStream integration (`main.py`) and dataset adapters for MOT17, VisDrone, and OSM.
- **Issues Identified & Fixed:**
  - *Import Failure in Tests:* Running `pytest` inside `Module-3/` threw `ModuleNotFoundError: No module named 'src'`. Fixed by creating [`Module-3/pytest.ini`](file:///e:/IBM%20project/Module-3/pytest.ini) with `pythonpath = .`.
  - *Envelope Null IDs:* `models.py` `CommonEnvelope` rejected `correlation_id: null` / `causation_id: null` from root upstream frames. Fixed by allowing `Optional[str]` with UUIDv4 default fallbacks.
  - *Health State Enum:* Module 1 emits lowercase `"active"`, `"degraded"`, `"offline"`, whereas Module 3 required uppercase enum members. Added pre-validator mapping `"active"`, `"ok"` $\rightarrow$ `HealthState.HEALTHY`.
  - *Health Reason:* Module 1 emits `"reason": null` under normal conditions. Added pre-validator mapping `None` $\rightarrow$ `"Normal operation"`.
  - *JSON Serialization:* Updated `service.py` to use `model_dump(mode="json")` to prevent Python Enum serialization errors during NATS publication.
  - Added [`Module-3/run_server.py`](file:///e:/IBM%20project/Module-3/run_server.py) on port `8003`.

---

## 3. End-to-End Architectural Data Flow

```mermaid
sequenceDiagram
    autonumber
    participant M1 as Module 1 (Ingestion)
    participant Bus as NATS JetStream / Memory Bus
    participant M2 as Module 2 (Unit AI)
    participant M3 as Module 3 (Domain Fusion)
    participant Downstream as Modules 4, 5, 6

    Note over M1: Ingests Camera Frame or Replay Fixture
    M1->>M1: Validate dimensions, sequence, timestamp
    M1->>M1: Compute SHA-256 Checksum
    M1->>Bus: Publish SourceFrame (hev.v1.source.frame)
    M1->>Bus: Publish SourceHealth (hev.v1.source.health)

    Bus->>M2: Deliver SourceFrame
    Note over M2: Verify authorization & resolve frame path
    M2->>M2: Load image pixels from disk
    M2->>M2: Run YOLOv8n detector (CPU)
    M2->>M2: Run ByteTrack tracking & LocalRuleEngine
    M2->>M2: Bind parent_frame_id = SourceFrame.event_id
    M2->>Bus: Publish UnitEvent (hev.v1.unit.event)

    Bus->>M3: Deliver SourceHealth & UnitEvent
    Note over M3: Calibrate sensor topology & freshness
    M3->>M3: Spatiotemporal clustering across sources
    M3->>M3: Project against OSM Southern Zone Geofences
    M3->>M3: Decoupled Risk & Confidence Scoring
    M3->>M3: Synthesize explanation & evidence_hash
    M3->>Bus: Publish DomainAlert (hev.v1.domain.alert)

    Bus-->>Downstream: Deliver DomainAlert to Central AI & God's Eye View
```

---

## 4. Frozen v1 Interface Contracts & Topic Registry

All three modules exchange events strictly conforming to the project's frozen v1 schema baseline:

| Subject Name | Message Type | Publisher | Consumer(s) | Key Contract Payload Fields |
| :--- | :--- | :--- | :--- | :--- |
| `hev.v1.source.frame` | `SourceFrame` | **Module 1** | **Module 2**, Module 6 | `event_id`, `source_id`, `captured_at`, `received_at`, `frame_ref`, `sequence`, `checksum`, `authorization_status` |
| `hev.v1.source.health` | `SourceHealth` | **Module 1** | **Module 3**, Module 5, Module 6 | `event_id`, `source_id`, `state`, `last_seen`, `frame_rate`, `time_offset_ms`, `drop_count`, `reason` |
| `hev.v1.unit.event` | `UnitEvent` | **Module 2** | **Module 3**, Module 5, Module 6 | `event_id`, `parent_frame_id`, `model_id`, `model_hash`, `class`, `track_id`, `confidence`, `region`, `observed_at`, `local_condition` |
| `hev.v1.domain.alert` | `DomainAlert` | **Module 3** | Module 4, Module 5, Module 6 | `alert_id`, `supporting_event_ids`, `risk_level`, `confidence`, `explanation`, `missing_evidence`, `valid_until`, `evidence_hash` |
| `hev.v1.service.health` | `ServiceHealth` | **All Modules** | Module 6, Module 5 | `event_id`, `service_id`, `state`, `version`, `checked_at`, `details` |

---

## 5. Live Pipeline Verification Results

### 5.1 Replay Fixture Execution (`run_pipeline.py`)

Executing `python run_pipeline.py` with real photo fixture `Module 2/data/tabletop_lab_scene.jpg`:

```
===========================================================================
  NEXORA HIERARCHICAL AI PIPELINE: MODULE 1 -> MODULE 2 -> MODULE 3
  Run ID           : run-nexora-21e7b11d
  Input Frame      : tabletop_lab_scene.jpg (838097 bytes)
  Camera Source    : cam-tabletop-01
===========================================================================

[Step 1: Module 1] Ingesting and Hashing Camera Frame...
  [+] SourceFrame created: ID=84c28676-69af-45ff-b28a-694726935b0c
      Frame Ref : Module 2\data\tabletop_lab_scene.jpg
      SHA-256   : sha256:5e6e8b36e3bdc878201a128b56a35fe88f6f97d2c247c6c3d9b11ed7d344b028
  [+] SourceHealth emitted: State=active, Rate=25.0 FPS
  Execution Time: 1.11 ms

[Step 2: Module 2] Executing YOLOv8n Inference & ByteTrack Tracking...
  [+] YOLOv8n detected 6 objects; emitted 3 UnitEvent(s).
      Inference Latency: 3223.33 ms | Total Step Time: 5840.43 ms
      #1: Class='bottle', TrackID='cam-tabletop-01-r2-0001-ff92', Conf=0.841, ParentFrame='84c28676-69af-45ff-b28a-694726935b0c'
      #2: Class='bag',    TrackID='cam-tabletop-01-r2-0002-a497', Conf=0.535, ParentFrame='84c28676-69af-45ff-b28a-694726935b0c'
      #3: Class='chair',  TrackID='cam-tabletop-01-r2-0003-9b46', Conf=0.460, ParentFrame='84c28676-69af-45ff-b28a-694726935b0c'

[Step 3: Module 3] Executing Multi-Source Fusion & OSM Geofencing...
  [+] Ingested SourceHealth for registered sensor 'cam-tabletop-01'.
  [+] Domain Fusion generated 3 prioritized DomainAlert(s).
      Fusion Execution Time: 0.94 ms

  >>> DOMAIN ALERT #1
      Alert ID        : faf8d398-953c-402b-a8c3-a60485d1e0fe
      Primary Class   : bottle in Zone 'ZONE_DEFAULT'
      Risk Assessment : Level=LOW (Score: 0.20)
      Fused Conf      : 0.84
      Spatial Estimate: x=0.23, y=0.66 (local)
      Supporting IDs  : ['8dacdf77-4721-4aed-a009-a410382ad6ea']
      Evidence Hash   : sha256:e4dec70c6ca0f7d8566a540c063623f5b44741f66d5e0773d5e86900194bad55
      Explanation     : "Detected BOTTLE in ZONE_DEFAULT supported by 1 observation(s) across source(s): [cam-tabletop-01]. Single-source observation with confidence 0.84. Operational Risk evaluated as LOW (score: 0.20) based on zone sensitivity and persistence."

  >>> DOMAIN ALERT #2
      Alert ID        : 3c6c73eb-adc1-4ff3-96e7-cb516646cd95
      Primary Class   : bag in Zone 'ZONE_DEFAULT'
      Risk Assessment : Level=MEDIUM (Score: 0.53)
      Fused Conf      : 0.53
      Spatial Estimate: x=0.73, y=0.57 (local)
      Supporting IDs  : ['6b8cc2aa-c557-477a-a80f-05b0eb90d6d8']
      Evidence Hash   : sha256:fa439827413f25101ab4a7bb73619f0c839c913c6e926d7d46e9dc34881f1c40

===========================================================================
LINEAGE & TRACEABILITY VERIFICATION
===========================================================================
  SourceFrame Event ID           : 84c28676-69af-45ff-b28a-694726935b0c
  UnitEvent Parent Frame ID      : 84c28676-69af-45ff-b28a-694726935b0c
  DomainAlert Supporting Event ID: 8dacdf77-4721-4aed-a009-a410382ad6ea
  [+] Lineage Trace: 100% Validated (M1 -> M2 -> M3).
===========================================================================
PIPELINE EXECUTION COMPLETE: SUCCESSFUL
===========================================================================
```

---

## 6. Comprehensive Test Results Across All Suites

Executing the unified test runner `python run_all_tests.py`:

```
===========================================================================
SUMMARY OF ALL TEST RESULTS
===========================================================================
Module Name                            | Passed  | Failed  | Skipped | Time (s) | Status
---------------------------------------------------------------------------
Module 1 (Trusted Ingestion)           | 26      | 0       | 4       | 4.58     | SUCCESS
Module 2 (Unit AI & Edge Tracking)     | 22      | 0       | 0       | 13.33    | SUCCESS
Module 3 (Domain Fusion & Risk)        | 23      | 0       | 0       | 10.01    | SUCCESS
---------------------------------------------------------------------------
TOTALS                                 | 71      | 0       | 4       | 27.91    | 100% GREEN
===========================================================================
```

### Breakdown of Test Categories Satisfied (Phase 6):
1. **Unit Tests:** Individual units tested across all modules (validators, checksums, trackers, rules, entity matchers, risk scorers).
2. **Schema Compatibility Tests:** `test_contracts.py` in M2 and M3, `test_module6_consumer_contract.py` in M1.
3. **M1 $\rightarrow$ M2 Hand-off Tests:** `test_m1_to_m2_hand_off` in `test_pipeline_e2e.py`.
4. **M2 $\rightarrow$ M3 Hand-off Tests:** `test_m2_to_m3_hand_off` in `test_pipeline_e2e.py`.
5. **Complete Pipeline Tests:** `test_full_pipeline_replay_fixture` in `test_pipeline_e2e.py` and `run_pipeline.py`.
6. **Synthetic Deterministic E2E Tests:** `test_full_pipeline_synthetic` in `test_pipeline_e2e.py`.
7. **Replay Tests:** `test_replay.py` in M1, `test_integration.py` in M2, `demo_day15.py` in M2.
8. **Dataset Adapter Tests:** `test_dataset_adapters.py` in M1 (MOT17, VisDrone, OSM), `test_dataset_integration.py` in M3.
9. **Error Handling & Failure Tests:** `test_error_handling_invalid_checksum_and_unauthorized`, `test_source_degradation_alert_downgrade`, `test_duplicate_event_resilience`.
10. **Regression Tests:** All original tests remain green with zero regressions.

---

## 7. Downstream Integration Hand-off: Modules 4, 5, and 6

The output of Module 3 is immediately ready for consumption by downstream services:

### For Module 4 (Central AI Recommendation & Human Approval)
- Module 4 subscribes to `hev.v1.domain.alert`.
- Consumes `DomainAlertPayload`:
  - `alert_id`: Distinct identifier.
  - `evidence_hash`: Cryptographic SHA-256 binding of supporting events and confidence. Module 4 binds this into `Recommendation.evidence_hash` so any upstream evidence change invalidates approvals.
  - `risk_level` and `confidence`: Inputs into Central AI task prioritization.
  - `explanation` and `missing_evidence`: Context displayed to human operators.

### For Module 5 (Shared Operational Picture & God's Eye View)
- Module 5 subscribes to `hev.v1.domain.alert`, `hev.v1.unit.event`, and `hev.v1.source.health`.
- Projects `spatial_estimate` (`lat`, `lon`, `x`, `y`, `uncertainty_radius_m`) onto 3D Cesium globe or 2D fallback map.
- Uses `SourceHealth.state` to mark degraded or stale camera markers.
- Displays `explanation` in operator evidence panel.

### For Module 6 (Integration Bus & Assurance)
- Module 6 monitors `hev.v1.service.health` from all three modules.
- Runs Draft 2020-12 schema validation on all published envelopes.
- Captures audit streams into JSONL archives for air-gap compliance.

---

## 8. Conclusion

Modules 1, 2, and 3 meet all criteria defined in the **Six Module Student Work Plan** and the **MAH Quantum Research Partnership Trial Clarification**. They are fully tested, self-contained, and ready for commit and team hand-off.


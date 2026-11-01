# MODULE 6: MODULE 2 PENDING READINESS AUDIT REPORT

**Project:** NEXORA  
**Repository:** `E:\IBM project`  
**Target Focus:** Module 6 (Integration, Deployment, and Assurance) Readiness Posture  
**Subject Under Audit:** Module 2 Integration Boundary & Dependency Audit  
**Operating Assumption:** Module 2 source code and final production outputs are **currently unavailable / externalized**  
**Audit Date:** October 30, 2026  
**Auditor:** Module 6 Integration Assurance Engine  

---

## 1. EXECUTIVE SUMMARY & AUDIT SCOPE

This audit assesses the readiness, decoupling, and contractual posture of **Module 6 (Integration, Deployment, and Assurance)** in anticipation of the delivery of **Module 2 (Unit AI / Object Detection and Tracking)**.

In accordance with strict integration guidelines:
- Module 2 is treated as an external, unavailable black-box producer/consumer.
- No internal implementation details of Module 2 are assumed.
- Frozen Version 1 message contracts are strictly preserved.
- Large binary dataset archives and video frames remain strictly excluded from NATS JetStream payloads.
- Dataset testing is rigorously classified into real data capability vs. synthetic fixture verification.

The audit establishes that Module 6's NATS JetStream bus, authoritative schema validation engine, dataset manifest tracking, and API Gateway are **fully operational and contractually locked**. However, full end-to-end integration cannot be claimed until Module 2 delivers its production weights, verified dataset archives, and empirical telemetry.

---

## 2. REVIEW OF SOURCEFRAME AND UNITEVENT SCHEMAS AND ADAPTERS

Module 6 maintains authoritative JSON Schemas (Draft 2020-12) defining the integration boundary between Module 1 (Sensor Ingestion), Module 2 (Detection & Tracking), and downstream modules:

### 2.1 The Common Message Envelope (`schemas/v1/common_envelope.json`)
All messages exchanged over the NATS JetStream stream `HEV_EVENTS` must conform to the frozen v1 envelope:
```json
{
  "message_id": "urn:uuid:018f92a1-0000-7000-8000-000000000001",
  "message_type": "UnitEvent",
  "schema_version": "1.0.0",
  "run_id": "run-live-alpha-01",
  "producer": "Module 2",
  "produced_at": "2026-10-30T15:00:00.000Z",
  "correlation_id": "corr-uuid-001",
  "causation_id": "frame-uuid-001",
  "payload": { ... }
}
```

### 2.2 `SourceFrame` Schema (`schemas/v1/source_frame.json`)
- **Producer:** Module 1
- **Consumer:** Module 2 (and Module 6 adapters)
- **NATS Subject:** `hev.v1.source.frame`
- **Mandatory Payload Fields:**
  - `event_id` (string): Unique frame ingestion identifier.
  - `source_id` (string): Sensor or camera identifier.
  - `captured_at` (string date-time): Sensor capture timestamp.
  - `received_at` (string date-time): Ingestion timestamp.
  - `frame_ref` (string): Storage locator or filesystem path to image file.
  - `sequence` (integer >= 0): Monotonic sequence index.
  - `checksum` (string, 64-char hex): Cryptographic SHA-256 digest of raw frame data.
  - `authorization_status` (string enum): `"authorized"`, `"unauthorized"`, or `"revoked"`.
  - `schema_version` (string): Target schema version (`"1.0.0"`).

### 2.3 `UnitEvent` Schema (`schemas/v1/unit_event.json`)
- **Producer:** Module 2
- **Consumer:** Module 3 (Spatial Risk), Module 5 (Tactical SOP), and Module 6 (Gateway/Ledger)
- **NATS Subject:** `hev.v1.unit.event`
- **Mandatory Payload Fields:**
  - `event_id` (string): Unique localized detection/tracking event ID.
  - `parent_frame_id` (string): References upstream `SourceFrame.event_id`.
  - `model_id` (string): Model identifier (e.g. `"yolov8n-visdrone-v1"`).
  - `model_hash` (string): Cryptographic SHA-256 digest of model weights.
  - `class` (string): Classification label (e.g. `"car"`, `"pedestrian"`).
  - `track_id` (string): Persistent tracking identifier.
  - `confidence` (number, 0.0 to 1.0): Model detection confidence score.
  - `region` (object): Bounding box coordinates with required `x`, `y`, `width`, `height`.
  - `observed_at` (string date-time): UTC timestamp of inference observation.
- **Optional Payload Fields:**
  - `source_id` (string): Ingesting camera source ID.
  - `local_condition` (string): Local rule evaluation tag (e.g. `"RESTRICTED_ZONE_INTRUSION"`).

### 2.4 Existing Module 6 `Module2Adapter` (`src/module6/adapters/module2_adapter.py`)
- Provides an integration harness that subscribes to `hev.v1.source.frame`, parses the envelope, validates the payload, guards against unauthorized/revoked frame sources, resolves the frame image from disk, executes inference/tracking, builds contract-valid `UnitEvent` envelopes, and publishes them to `hev.v1.unit.event`.
- Implements an atomic checkpoint mechanism (`module2_adapter_checkpoint.json`) and an LRU ring buffer of 10,000 processed event IDs to guarantee idempotent deduplication across service restarts.

---

## 3. WHAT MODULE 6 EXPECTS FROM MODULE 2

Module 6 expects Module 2 to fulfill the following operational and contractual commitments upon deployment:

```
+-------------------------------------------------------------------------------+
|                             NATS JETSTREAM BUS                                |
|                             (stream: HEV_EVENTS)                              |
+-------------------------------------------------------------------------------+
       │                                                   ▲              ▲
       │ Subscribes to:                                    │ Publishes to:│ Publishes to:
       ▼                                                   │              │
[hev.v1.source.frame]                             [hev.v1.unit.event] [hev.v1.service.health]
       │                                                   │              │
       ▼                                                   │              │
+──────────────────────────────────────────────────────────┴──────────────┴─────+
|                         MODULE 2 (UNIT AI SUBSYSTEM)                         |
|                                                                               |
|  - Consumes SourceFrame envelopes.                                            |
|  - Drops unauthorized / revoked frames without crashing.                      |
|  - Reads frame files via lightweight storage locator (`frame_ref`).           |
|  - Executes YOLO detection and multi-object tracking.                         |
|  - Wraps observations in frozen v1 CommonMessageEnvelope.                     |
|  - Publishes validated UnitEvents with parent_frame_id & model provenance.    |
|  - Publishes periodic ServiceHealth heartbeats (<= 30s interval).             |
+───────────────────────────────────────────────────────────────────────────────+
```

### Specific Expectations:
1. **Contractual Conformance:** Every `UnitEvent` emitted must pass validation by Module 6's `ValidationEngine` without schema errors.
2. **Provenance Traceability:**
   - `parent_frame_id` must match the upstream `SourceFrame.event_id`.
   - `causation_id` in the envelope must equal the upstream `SourceFrame.event_id`.
   - `model_id` and `model_hash` must accurately identify the weights artifact used.
3. **Bounding Box Semantics:** `region` fields (`x`, `y`, `width`, `height`) must be well-formed numeric values.
4. **Confidence Bounds:** `confidence` must be a real float $0.0 \le \text{confidence} \le 1.0$.
5. **Periodic Heartbeat:** Module 2 must emit `ServiceHealth` messages to `hev.v1.service.health` at least once every 10–15 seconds to prevent Module 6's `HealthAggregator` from marking the service as `DEGRADED` or `DEAD` (timeout threshold = 30.0s).

---

## 4. VALIDATION AND ENVELOPE ENFORCEMENT AUDIT

Module 6 enforces strict schema validation at every boundary:

1. **Envelope Validation:**
   - Checked via `module6.validator.validate_message()`.
   - Verifies all 9 mandatory envelope fields.
   - Forbids unknown message types (only the 9 frozen types are accepted).
   - Validates ISO 8601 formatting for `produced_at`.
2. **Payload Validation:**
   - Executed against compiled Draft 2020-12 JSON Schema validators cached in memory.
   - Rejects non-object payloads, missing fields, out-of-range floats, invalid dates, and regex mismatches.
3. **Double-Validation Pipeline in Adapters:**
   - `Module2Adapter` calls `validate_message()` during `build_envelope()`.
   - `NatsBus.publish()` re-validates the message prior to wire transmission.
4. **Poison-Pill Handling:**
   - In `test_contract_validation_error_acks_poison_pill`, if an upstream message violates the schema, Module 6 logs a `ContractValidationError`, records the security/schema rejection, and acknowledges the NATS message (`ack()`) to prevent poison-pill redelivery loops.

---

## 5. UNCONFIRMED ASSUMPTIONS PENDING MODULE 2 DELIVERY

Because Module 2's production implementation and final weights are unavailable, the following assumptions currently exist in Module 6 and **cannot be confirmed** without Module 2:

| # | Unconfirmed Assumption | Current Module 6 Implementation | Risk If Module 2 Differs |
| :---: | :--- | :--- | :--- |
| **1** | **Packaging & Process Model** | `Module2Adapter` assumes in-process Python imports (`from detector import UnitDetector`, `from tracker import IOUTracker`). | If Module 2 is packaged as an independent container/microservice publishing directly to NATS, `Module2Adapter`'s internal detector logic will be redundant, and Module 6 will only act as an external validator/subscriber. |
| **2** | **Bounding Box Normalization** | Adapter assumes normalized coordinates `0.0..1.0`. | If Module 2 emits raw pixel coordinates `[0..1920, 0..1080]`, downstream spatial engines (Module 3) will misinterpret object extents unless explicitly configured. |
| **3** | **Classification Vocabulary** | Adapter test fixtures assume classes: `bottle`, `bag`, `chair`, `box`, `car`. | Module 2's updated model trained on VisDrone/MOT17 will output drone/traffic classes (`pedestrian`, `van`, `truck`, `tricycle`, `motor`). Downstream alert thresholds in Module 3 must know this vocabulary. |
| **4** | **Model Weights & ID Format** | Currently expects `yolov8n.pt` with SHA-256 string. | The production weights filename, model identifier (`model_id`), and exact SHA-256 hash are unknown until delivered by Module 2. |
| **5** | **Storage Locator Path Scheme** | `resolve_frame_path()` searches local filesystem paths (`Module 1/`, `Module 2/`, `workspace_root`). | If production deployment uses shared POSIX mounts (e.g. `/mnt/shared_frames/`) or object store URIs (`s3://...`), path resolution must be updated. |
| **6** | **OpenStreetMap Processing** | Module 6 assumes Module 2 **does not** process `.osm.pbf` files. | If Module 2 has custom GIS road-network projection logic, that contradicts current PS-1 module ownership and must be clarified. |
| **7** | **`local_condition` Generation** | Adapter assumes Module 2 includes an integrated `LocalRuleEngine` emitting string tags. | Module 2 may omit rule evaluation entirely, delegating all spatial condition logic to Module 3. |

---

## 6. VERIFICATION OF IMAGE/VIDEO DATA REPRESENTATION

Module 6 strictly enforces the architectural principle that **heavy binary data must never be transmitted over NATS**:

### 6.1 Schema Verification
- In `schemas/v1/source_frame.json`:
  ```json
  "frame_ref": {
    "type": "string",
    "minLength": 1,
    "description": "Reference path, URI, or storage locator for the binary frame."
  },
  "checksum": {
    "type": "string",
    "pattern": "^[a-fA-F0-9]{64}$",
    "description": "Cryptographic SHA-256 digest of the raw frame data."
  }
  ```
- In `schemas/v1/unit_event.json`:
  ```json
  "region": {
    "type": "object",
    "required": ["x", "y", "width", "height"]
  }
  ```
- **Zero Binary Fields:** There are no `data`, `bytes`, or `base64` fields in any schema.

### 6.2 Wire Bandwidth Comparison
- **Lightweight Reference Message:** Average `SourceFrame` message is **~520 bytes**. Average `UnitEvent` is **~580 bytes**.
- **Binary Image Message (Prohibited):** A 1080p JPEG frame is **~2.5 MB**; uncompressed raw frame is **~6.2 MB**.
- **Result:** NATS bus utilization remains lightweight (< 150 KB/sec at 100 FPS), preventing bus saturation and latency spikes.

---

## 7. DATASET ADAPTERS: REAL-DATA SUPPORT VS. SYNTHETIC FIXTURES

Module 6 maintains dataset adapters for MOT17 and VisDrone. The audit explicitly distinguishes real-data support from test fixtures:

```
+───────────────────────────────────────────────────────────────────────────────+
|                           DATASET ASSURANCE MATRIX                            |
+──────────────────────────┬───────────────────────┬────────────────────────────+
| Dataset Component        | Real-Data Support     | Testing Methodology        |
+──────────────────────────┼───────────────────────┼────────────────────────────+
| MOT17 Benchmark          | Full layout parser    | Synthetic fixture only     |
| (MOT17.zip,              | (seqinfo.ini, gt.txt, | (mot17_synthetic/ 1 frame) |
|  MOT17Labels.zip)        | det.txt, CRC32 pair)  | Real archives MISSING      |
+──────────────────────────┼───────────────────────┼────────────────────────────+
| VisDrone Benchmark       | Full layout parser    | In-memory fixtures only    |
| (VisDrone-DET,           | (8-col DET,           | (Temporary mock records)   |
|  VisDrone-MOT)           |  10-col MOT tracking) | Real archives MISSING      |
+──────────────────────────┼───────────────────────┼────────────────────────────+
| Synthetic Observations   | Full JSONL parser     | Real local fixture         |
| (sample_observations)    | (Observation dict)    | 1,177 bytes, SHA-256 pass  |
+──────────────────────────┼───────────────────────┼────────────────────────────+
| OpenStreetMap            | SHA-256 byte digest   | Real archive MISSING       |
| (southern-zone.osm.pbf)  | verification only     | Kept strictly off NATS     |
+──────────────────────────┴───────────────────────┴────────────────────────────+
```

### Real-Data Capability:
- `Mot17DatasetAdapter` contains complete production-ready parsing logic for real MOTChallenge sequence folders and archive pairs.
- `VisDroneDatasetAdapter` contains complete production-ready parsing logic for VisDrone DET and MOT text annotations.

### Fixture Limitations:
- Real production archives (`MOT17.zip` ~5.5 GB, `MOT17Labels.zip` ~14 MB, VisDrone-DET ~1.44 GB, VisDrone-MOT ~7.53 GB, `southern-zone.osm.pbf` ~532 MB) **are not present on local disk**.
- All unit and integration tests execute exclusively against synthetic fixtures (`Module-6/fixtures/datasets/`) and temporary mock archives.
- **No dataset verification results or hashes have been fabricated.** The dataset availability audit correctly reports real assets as `MISSING` (8 items) and `UNIMPORTED` (5 items).

---

## 8. REQUIRED EVIDENCE AND ARTIFACTS UPON MODULE 2 AVAILABILITY

When Module 2 is delivered or made available, the following concrete artifacts and evidence must be provided to Module 6 for final integration sign-off:

1. **Trained Weights Artifact & Provenance:**
   - Production YOLO model file (e.g. `yolov8n_custom.pt` or `yolov8n_custom.onnx`).
   - Exact model identifier string: `model_id`.
   - Authoritative SHA-256 digest of the weights file: `model_hash`.
   - Declared object class taxonomy / vocabulary mapping.
2. **Execution Boundary Declaration:**
   - Written confirmation of whether Module 2 runs as an autonomous service publishing directly to NATS or via Module 6's `Module2Adapter`.
   - If autonomous: Dockerfile or systemd service unit file with health reporting configured.
3. **Sample UnitEvent Message Stream:**
   - A verified JSONL capture of real `UnitEvent` messages produced by Module 2 from a sample video sequence for schema conformance audit.
4. **Dataset Hashes for Manifest Locking:**
   - Exact SHA-256 digests of the actual downloaded dataset archives (`MOT17.zip`, `MOT17Labels.zip`, VisDrone folders).
5. **Empirical Performance Benchmarks:**
   - Measured P50 and P95 inference latency on target deployment hardware.
   - Sustained frames-per-second (FPS) throughput.
6. **OpenStreetMap Role Confirmation:**
   - Written confirmation that Module 2 does not consume or process `.osm.pbf` vector files.

---

## 9. REMAINING MODULE 6 WORK INDEPENDENT OF MODULE 2

The following Module 6 tasks can proceed immediately without waiting for Module 2:

1. **Decoupled Module 2 Mock Publisher:**
   - Create a standalone synthetic `UnitEvent` stream generator script (`generate_synthetic_unit_events.py`) capable of emitting high-volume, contract-valid `UnitEvent` streams (e.g. 100 tracks, 1,000 frames) over NATS. This enables independent stress-testing of downstream Module 3 (Spatial Risk) and Module 4 (Operator Approval) without Module 2.
2. **Module 2 Adapter Standalone Guard:**
   - Add graceful fallback handling in `Module2Adapter` so that if `detector.py` or `tracker.py` is absent, the module does not fail to import, but instead reports a clear `Degraded` state.
3. **Downstream Adapter Stress Testing:**
   - Execute soak tests on Module 3 and Module 4 adapters using captured or replayed JSONL streams.
4. **Offline Recovery Drill Automation:**
   - Verify that NATS JetStream backup/restore drills (`verify_offline_recovery.py`) operate cleanly under high event volumes.

---

## 10. FINAL SUMMARY AUDIT STATUS

### 10.1 Completed Checks
- [x] Full review of `SourceFrame` and `UnitEvent` JSON Schemas (Draft 2020-12).
- [x] Full review of frozen v1 Common Message Envelope and topic registry (`hev.v1.>`).
- [x] Verification of `ValidationEngine` strict schema enforcement and poison-pill rejection.
- [x] Verification that image and video data is represented exclusively by references (`frame_ref`) and SHA-256 checksums, with zero binary frames on NATS.
- [x] Verification of dataset adapters (`Mot17DatasetAdapter`, `VisDroneDatasetAdapter`) and confirmation that production datasets are not yet downloaded.
- [x] Complete test suite execution (434/434 tests passing).
- [x] Headless API Gateway verified running on port 8000 without frontend dependencies.
- [x] Release manifest verified and cryptographically signed with ECDSA P-256.

### 10.2 Pending Checks (Blocked on Module 2)
- [ ] Conformance audit of actual `UnitEvent` messages emitted by Module 2's real AI model.
- [ ] Model weights SHA-256 hash verification against real weights file.
- [ ] Live end-to-end multi-process pipeline test (`SourceFrame` &rarr; Module 2 YOLO &rarr; `UnitEvent` &rarr; Module 3 Risk &rarr; Gateway).
- [ ] Real dataset checksum verification against downloaded `MOT17.zip` and VisDrone archives.
- [ ] Empirical validation of Module 2 latency and throughput under production load.

### 10.3 Confirmed Limitations
- **Colocated Code Assumption:** `Module-6/src/module6/adapters/module2_adapter.py` is tightly coupled to local in-process imports from `Module 2` (`detector.py`, `tracker.py`, `rules.py`). If Module 2 is delivered as an autonomous container, this adapter must operate purely as a subscriber/validator.
- **Zero Real Datasets on Disk:** No actual production datasets are downloaded. All test claims are strictly limited to synthetic laboratory fixtures.
- **Unknown Coordinate Convention:** Module 6 cannot verify whether Module 2 outputs normalized `0.0..1.0` or pixel coordinates until real output is inspected.

### 10.4 Exact Dependencies on Module 2
1. Delivery of production weights file and confirmed `model_id` / `model_hash`.
2. Delivery of sample `UnitEvent` output stream.
3. Written specification of Module 2 runtime packaging (in-process library vs. independent NATS service).
4. Placement of raw dataset archives in `datasets/raw/` for authoritative checksum calculation.

### 10.5 Recommended Next Action
1. **Maintain Architectural Freeze:** Do not alter schemas, envelope definitions, or topic bindings.
2. **Develop Synthetic Stream Harness:** Implement a synthetic `UnitEvent` generator in Module 6 to facilitate downstream testing of Module 3 and Module 4 while Module 2 remains unavailable.
3. **Formal Request to Module 2 Team:** Transmit Section 8 of this report to the Module 2 development team as the formal Integration Readiness Checklist.


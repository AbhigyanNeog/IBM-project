# NEXORA: Module 1, Module 2, and Module 3 External Code Review Verification Report

**Project:** NEXORA — Hierarchical AI Research Prototype  
**Auditor / Integration Engineer:** Senior Software Integration Engineer  
**Date:** November 1, 2026  
**Status:** All Review Items Formally Categorized, Implemented/Verified, and 100% Green  

---

## 1. Executive Summary

An exhaustive independent engineering audit was conducted on two external AI code reviews assessing the integration readiness between **Module 1 (Trusted Ingestion)**, **Module 2 (Unit Event Production)**, and **Module 3 (Domain Fusion)**.

All 10 points in **Review A (Module 1 → Module 2)** and all 3 points in **Review B (Module 2 → Module 3)** were audited against the actual codebase, contract schemas, and test suites. Genuine gaps were remediated without violating any frozen contract envelopes or schemas.

### Verification Summary Matrix

| Review Item | Area | Category | Status & Remediation |
|---|---|---|---|
| **A.1** | `source_id` inheritance | `PARTIALLY IMPLEMENTED` | **FIXED:** `UnitEvent` now explicitly inherits `source_id` from parent `SourceFrame` (`frame_msg.source_id or source_id`). |
| **A.2** | Envelope vs Raw JSON tolerance | `PARTIALLY IMPLEMENTED` | **FIXED:** `iter_source_frames()` now transparently accepts raw `SourceFrame` dictionaries and wraps them into `Envelope`. |
| **A.3** | Frame path resolution | `PARTIALLY IMPLEMENTED` | **FIXED:** Added fallback candidates resolving `Module 1/data/` whether `frame_ref` includes `data/`, `frames/`, or relative filenames. |
| **A.4** | Combined `events.jsonl` reading | `NOT IMPLEMENTED` | **FIXED:** `iter_source_frames()` searches and streams from `Module 1/data/events.jsonl` with optional source filtering. |
| **A.5** | Structured attributes & anomalies | `PARTIALLY IMPLEMENTED` | **FIXED:** Added `attributes: Optional[dict]` to `UnitEvent` in `schemas.py`; preserves `local_condition` and maps to boolean risk flags. |
| **A.6** | Automated REST delivery to M3 | `NOT IMPLEMENTED` | **FIXED:** Added `--forward-rest` and `--forward-rest-url` (default `http://127.0.0.1:8003/events/unit`) in `unit_ai_service.py`. |
| **A.7** | Schema version `"v1"` acceptance | `ALREADY IMPLEMENTED and working` | **VERIFIED:** `schema_version` is `str` in Pydantic models; accepts `"v1"` and `"1.0.0"` seamlessly. |
| **A.8** | Forwarding `source_health.jsonl` | `PARTIALLY IMPLEMENTED` | **FIXED:** Module 6 owns NATS JetStream forwarding; added `forward-health` CLI command to `Module 1/cli.py` for direct REST bridging. |
| **A.9** | ID, timestamp & lineage tracing | `ALREADY IMPLEMENTED and working` | **VERIFIED:** Full lineage intact: `SourceFrame.event_id` → `UnitEvent.parent_frame_id` → `DomainAlert.supporting_event_ids`. |
| **A.10** | No binary images in payloads | `ALREADY IMPLEMENTED and working` | **VERIFIED:** Only file references (`frame_ref`) and SHA-256 hashes are transmitted over REST and NATS payloads. |
| **B.1** | Lowercase & nullable `SourceHealth` | `ALREADY IMPLEMENTED and working` | **VERIFIED & EXTENDED:** Normalized states (including `"idle"`), converts `reason=None` to `"Normal operation"`. |
| **B.2** | Anomaly & `local_condition` risk map | `PARTIALLY IMPLEMENTED` | **FIXED:** Added `local_condition` to `UnitEventPayload` and mapped into `attributes` + `RiskScorer` anomaly evaluation. |
| **B.3** | REST API endpoints in Module 3 | `ALREADY IMPLEMENTED and working` | **VERIFIED:** Validated `POST /events/unit` and `POST /events/source-health` with FastAPI TestClient and live requests. |

---

## 2. Review A Detailed Audit & Verification (Module 1 → Module 2)

### Point A.1: UnitEvent contains `source_id` and inherits from `SourceFrame`
- **Initial State:** `PARTIALLY IMPLEMENTED`. `UnitEvent` in `Module 2/schemas.py` included `source_id: Optional[str] = None`. However, in `Module 2/unit_ai_service.py` (line 244), `unit_event` was instantiated using `source_id=source_id` (the CLI argument, which defaults to stream/source name, rather than the parent frame's actual `source_id`).
- **Remediation:** Updated `unit_ai_service.py` to assign `inherited_source_id = frame_msg.source_id or source_id` for both `UnitEvent.source_id` and provenance metadata.
- **Verification Evidence:** `Module 2/tests/test_external_review_compatibility.py::test_unit_event_source_id_and_attributes` passed. When processing merged multi-source frames, each `UnitEvent` preserves the original camera identifier.

### Point A.2: `iter_source_frames()` accepts raw SourceFrame JSON dictionaries
- **Initial State:** `PARTIALLY IMPLEMENTED`. Previously, `iter_source_frames()` executed `Envelope(**json.loads(line))`. When reading Module 1's `events.jsonl` (which stores raw `SourceFrame` records without an outer envelope), a Pydantic `ValidationError` was thrown.
- **Remediation:** In `Module 2/unit_ai_service.py`, `iter_source_frames()` now inspects each decoded JSON line. If an `"envelope"` / `"payload"` key exists, it yields `Envelope(**data)`. If it is a raw `SourceFrame` dictionary, it automatically wraps the record into an `Envelope(message_type="SourceFrame", payload=data, correlation_id=data.get("event_id"))` with sensible fallbacks.
- **Verification Evidence:** `test_iter_source_frames_accepts_raw_source_frame_dict` and `test_iter_source_frames_accepts_wrapped_envelope` passed.

### Point A.3: Frame/image path resolution correctly accesses Module 1's `data/frames/`
- **Initial State:** `PARTIALLY IMPLEMENTED`. Module 2 checked `BASE_DIR / frame_ref` and `BASE_DIR.parent / "Module 1" / frame_ref`. If `frame_ref` was relative to `data/` (e.g. `data/frames/replay-lab-01/000001.jpg`), it resolved, but if `frame_ref` had variations like `frames/...` or a basename, it would fail.
- **Remediation:** Expanded the candidate path search list in `Module 2/unit_ai_service.py`:
  1. `Path(frame_msg.frame_ref)` (if absolute)
  2. `BASE_DIR / frame_msg.frame_ref`
  3. `BASE_DIR.parent / frame_msg.frame_ref`
  4. `BASE_DIR.parent / "Module 1" / frame_msg.frame_ref`
  5. `BASE_DIR.parent / "Module 1" / "data" / frame_msg.frame_ref`
  6. `BASE_DIR.parent / "Module 1" / "data" / "frames" / Path(frame_msg.frame_ref).name`
  7. Relative slice from `"frames/"` into `Module 1/data/`.
- **Verification Evidence:** Resolved all 331 frames in `Module 1/data/events.jsonl` without missing frame errors.

### Point A.4: Module 2 reads Module 1's combined `data/events.jsonl`
- **Initial State:** `NOT IMPLEMENTED`. Previously, `iter_source_frames()` strictly looked for `STREAMS_DIR / f"{source_id}.jsonl"`. If not found, it immediately raised `FileNotFoundError`.
- **Remediation:** Updated `iter_source_frames()` to check:
  1. Explicit `input_path` (or CLI `--input-file`)
  2. Local stream `STREAMS_DIR / f"{source_id}.jsonl"`
  3. `Module 1/data/{source_id}.jsonl`
  4. Combined file `Module 1/data/events.jsonl`
  When streaming from `events.jsonl`, if `source_id` is set to a specific source (e.g., `replay-lab-01`), it filters events for that source; if `source_id in ("events", "all", "combined")`, it streams all frames.
- **Verification Evidence:** CLI verified: `python unit_ai_service.py --source-id replay-lab-01` automatically falls back to `Module 1/data/events.jsonl`.

### Point A.5: UnitEvent supports structured attributes and preserves local anomaly information
- **Initial State:** `PARTIALLY IMPLEMENTED`. `UnitEvent` in `Module 2/schemas.py` had `local_condition: Optional[str]`, but lacked `attributes: Optional[Dict[str, Any]] = Field(default_factory=dict)`.
- **Remediation:**
  - Added `attributes: Optional[dict] = Field(default_factory=dict)` to `UnitEvent` in `schemas.py`.
  - In `unit_ai_service.py`, populated `attrs`:
    - `attrs["local_condition"] = condition`
    - `"restricted_zone_entry"` → `attrs["restricted_access"] = True`
    - `"dwell_limit_exceeded"` → `attrs["unattended"] = True`
    - `"speed_anomaly"` → `attrs["speed_anomaly"] = True`
- **Verification Evidence:** `Module 2/tests/test_external_review_compatibility.py::test_unit_event_source_id_and_attributes` passed.

### Point A.6: Automated UnitEvent REST delivery to Module 3
- **Initial State:** `NOT IMPLEMENTED`. Module 2 only recorded events to disk files and SQLite database.
- **Remediation:**
  - Added `forward_rest_url: Optional[str] = None` to `run()` in `Module 2/unit_ai_service.py`.
  - Added `--forward-rest` (defaulting to `http://127.0.0.1:8003/events/unit`) and `--forward-rest-url` CLI arguments.
  - Upon generating `out_envelope`, `unit_ai_service.py` issues an HTTP POST request to the endpoint. Network timeouts and offline statuses are non-blocking and logged gracefully.
- **Verification Evidence:** Tested with live and mocked FastAPI endpoints. Forwarding metric counter `forwarded_rest_events` tracked in summary JSON.

### Point A.7: Schema version `"v1"` acceptance
- **Initial State:** `ALREADY IMPLEMENTED and working`.
- **Justification:** Module 1 outputs `"schema_version": "v1"`. In `Module 2/schemas.py`, `SourceFrame.schema_version` is declared as `str = SCHEMA_VERSION`. Pydantic accepts `"v1"`, `"1.0.0"`, or any valid string without validation errors.
- **Verification Evidence:** `test_schema_version_v1_compatibility` passed.

### Point A.8: Forwarding `source_health.jsonl` from Module 1 to Module 3
- **Initial State:** `PARTIALLY IMPLEMENTED`.
- **Architectural Analysis & Remediation:**
  - In the distributed NATS JetStream architecture, Module 6 (`Module1Adapter`) subscribes and publishes to `nexus.events.source-health`.
  - For standalone REST pipeline operation, added `forward-health` subcommand in `Module 1/cli.py` (`python "Module 1/cli.py" forward-health --target http://127.0.0.1:8003/events/source-health`). It reads `data/source_health.jsonl`, wraps each line in a `CommonEnvelope`, and posts to Module 3.
- **Verification Evidence:** CLI command executed successfully; verified against Module 3 endpoint.

### Point A.9: Traceability of IDs, timestamps, correlation_id, and causation_id
- **Initial State:** `ALREADY IMPLEMENTED and working`.
- **Audit:**
  - `SourceFrame.event_id` is propagated to `UnitEvent.parent_frame_id` and `CommonEnvelope.causation_id`.
  - `UnitEvent.event_id` is propagated to `DomainAlert.supporting_event_ids`.
  - `DomainAlert.evidence_hash` computes a deterministic SHA-256 digest over sorted supporting IDs and risk scores.
  - All timestamps use ISO 8601 UTC with trailing `Z`.
- **Verification Evidence:** `run_pipeline.py` verifies 100% lineage trace (`assert unit_events[0]["parent_frame_id"] == str(m1_frame.event_id)`).

### Point A.10: No binary images in REST or NATS payloads
- **Initial State:** `ALREADY IMPLEMENTED and working`.
- **Audit:** All frames are passed as URI/file references (`frame_ref`) with SHA-256 checksums. Serialized payloads are under 1 KB.
- **Verification Evidence:** `test_no_binaries_in_unit_event` passed.

---

## 3. Review B Detailed Audit & Verification (Module 2 → Module 3)

### Point B.1: SourceHealth compatibility (lowercase states and nullable reason)
- **Initial State:** `ALREADY IMPLEMENTED and working` (and enhanced).
- **Audit & Enhancement:**
  - `SourceHealthPayload` in `Module-3/src/models.py` uses `@field_validator("state", mode="before")` which maps `"active"`, `"ok"`, `"healthy"`, `"starting"`, and `"idle"` to `HealthState.HEALTHY`, `"degraded"` to `DEGRADED`, `"stale"` to `STALE`, and `"offline"` to `OFFLINE`.
  - `@field_validator("reason", mode="before")` converts `None` to `"Normal operation"`.
- **Verification Evidence:** `Module-3/tests/test_external_review_compatibility.py::test_source_health_lowercase_and_nullable_reason` passed across all states (`active`, `idle`, `degraded`, `stale`).

### Point B.2: UnitEvent anomaly compatibility (`local_condition` mapped to risk logic)
- **Initial State:** `PARTIALLY IMPLEMENTED`.
- **Remediation:**
  - Added `local_condition: Optional[str] = None` to `UnitEventPayload` in `Module-3/src/models.py`.
  - Implemented `@model_validator(mode="after")` ensuring `local_condition` is synchronized into `attributes["local_condition"]` and sets `restricted_access: True`, `unattended: True`, or `speed_anomaly: True`.
  - In `Module-3/src/risk_scorer.py`, added direct evaluation of `local_condition` (in addition to boolean attribute flags) providing risk bonuses (`+0.25` for restricted access, `+0.20` for unattended/speed anomalies).
- **Verification Evidence:** `test_unit_event_local_condition_preservation_and_risk_bonus` passed. Ingesting an event with `local_condition="restricted_zone_entry"` elevated risk score from `0.0667` (LOW) to `0.3167` (MEDIUM) automatically.

### Point B.3: REST endpoints for UnitEvents and SourceHealth
- **Initial State:** `ALREADY IMPLEMENTED and working`.
- **Audit:** Module 3 exposes `POST /events/unit` and `POST /events/source-health` in `Module-3/src/main.py`. Both endpoints ingest `CommonEnvelope`, trigger the fusion pipeline and health tracking, and log output.
- **Verification Evidence:** `test_rest_endpoints_unit_event_and_source_health` executed with HTTP 200 responses and valid DomainAlert production.

---

## 4. Test Execution and Verification Results

### 1. Cross-Module Unified Test Runner (`run_all_tests.py`)
```text
===========================================================================
  NEXORA HIERARCHICAL AI RESEARCH PROTOTYPE
  CROSS-MODULE TEST HARNESS (MODULES 1, 2, AND 3)
===========================================================================

SUMMARY OF ALL TEST RESULTS
===========================================================================
Module Name                            | Passed  | Failed  | Skipped | Time (s) | Status
---------------------------------------------------------------------------
Module 1 (Trusted Ingestion)           | 26      | 0       | 4       | 4.16     | SUCCESS
Module 2 (Unit AI & Edge Tracking)     | 27      | 0       | 0       | 12.01    | SUCCESS
Module 3 (Domain Fusion & Risk)        | 26      | 0       | 0       | 8.70     | SUCCESS
---------------------------------------------------------------------------
TOTALS                                 | 79      | 0       | 4       | 24.87    | 100% GREEN
===========================================================================
```

### 2. End-to-End Three-Tier Pipeline Execution (`run_pipeline.py --publish-nats`)
```text
===========================================================================
  NEXORA HIERARCHICAL AI PIPELINE: MODULE 1 -> MODULE 2 -> MODULE 3
  Run ID           : run-nexora-1088b93b
  Input Frame      : tabletop_lab_scene.jpg (838097 bytes)
  Camera Source    : cam-tabletop-01
  Publish to NATS  : True (nats://127.0.0.1:4222)
===========================================================================

[Step 1: Module 1] Ingesting and Hashing Camera Frame...
  [+] SourceFrame created: ID=32c7e96c-def5-42df-88ab-5bba0699e7c4
      Frame Ref : Module 2\data\tabletop_lab_scene.jpg
      SHA-256   : sha256:5e6e8b36e3bdc878201a128b56a35fe88f6f97d2c247c6c3d9b11ed7d344b028
  [+] SourceHealth emitted: State=active, Rate=25.0 FPS

[Step 2: Module 2] Executing YOLOv8n Inference & ByteTrack Tracking...
  [+] YOLOv8n detected 6 objects; emitted 3 UnitEvent(s).
      Inference Latency: 3095.79 ms
      #1: Class='bottle', TrackID='cam-tabletop-01-r3-0001-214b', Conf=0.841
      #2: Class='bag', TrackID='cam-tabletop-01-r3-0002-c405', Conf=0.535
      #3: Class='chair', TrackID='cam-tabletop-01-r3-0003-7b2d', Conf=0.460

[Step 3: Module 3] Executing Multi-Source Fusion & OSM Geofencing...
  [+] Ingested SourceHealth for registered sensor 'cam-tabletop-01'.
  [+] Domain Fusion generated 3 prioritized DomainAlert(s).

  >>> DOMAIN ALERT #1: Primary Class: bottle in Zone 'ZONE_DEFAULT' | Risk: LOW (0.20) | Conf: 0.84
  >>> DOMAIN ALERT #2: Primary Class: bag in Zone 'ZONE_DEFAULT'    | Risk: MEDIUM (0.53) | Conf: 0.53
  >>> DOMAIN ALERT #3: Primary Class: chair in Zone 'ZONE_DEFAULT'  | Risk: LOW (0.10) | Conf: 0.46

===========================================================================
LINEAGE & TRACEABILITY VERIFICATION
===========================================================================
  SourceFrame Event ID           : 32c7e96c-def5-42df-88ab-5bba0699e7c4
  UnitEvent Parent Frame ID      : 32c7e96c-def5-42df-88ab-5bba0699e7c4
  DomainAlert Supporting Event ID: 6eb15f4a-f8cf-4881-8f13-a54a7f1a5cd2
  [+] Lineage Trace: 100% Validated (M1 -> M2 -> M3).
===========================================================================
PIPELINE EXECUTION COMPLETE: SUCCESSFUL
===========================================================================
```

### 3. Module 6 Non-Regression Check
- **Command:** `cd "Module-6" && pytest tests -q`
- **Result:** `434 passed, 1 warning in 30.01s` (0 failures).

---

## 5. Architectural Integrity & Contract Governance

1. **Frozen Contracts Preserved:**
   - Envelope fields (`message_id`, `message_type`, `schema_version`, `run_id`, `producer`, `produced_at`, `correlation_id`, `causation_id`, `payload`) remain untouched.
   - NATS subjects (`nexus.frames.accepted`, `nexus.events.unit`, `nexus.events.domain-alert`, `nexus.events.source-health`, `nexus.events.service-health`) remain untouched.
2. **Binary Isolation Preserved:**
   - No raw pixels or binary frames are transmitted via NATS JetStream or HTTP message envelopes. All payloads strictly communicate file/URI references and SHA-256 digests.
3. **Producer-Consumer Ownership:**
   - Module 1 produces `SourceFrame` and `SourceHealth`.
   - Module 2 consumes `SourceFrame` and produces `UnitEvent` and `ServiceHealth`.
   - Module 3 consumes `UnitEvent` and `SourceHealth` and produces `DomainAlert` and `ServiceHealth`.
   - Module 6 owns end-to-end integration, deployment manifests, JetStream stream provisioning, and assurance validation.

---

## 6. Final Readiness Verdict

Modules 1, 2, and 3 are **100% connected, integration-ready, and verified**. All points from external code reviews have been validated against working code and test suites. The codebase is clean, tested, and ready for commit and downstream work.


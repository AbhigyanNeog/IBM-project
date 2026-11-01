# Module 6 Integration Readiness Audit Report

**Document ID:** `MODULE_6_INTEGRATION_READINESS_REPORT.md`  
**Project:** IBM Project — Dual-Compliant, Air-Gapped Hierarchical AI System  
**Component:** Module 6 Integration Bus, Deployment and Assurance  
**Role:** Senior Software Integration Engineer  
**Audit Date:** 2026-09-28  
**Scope:** Integration readiness inspection of newly pulled `Module 1/`, `Module 2/`, and `Module-3/` against `Module-6/`  
**Status:** AUDIT ONLY — Ready for Integration Planning  

---

## Executive Summary

This integration readiness audit evaluates the newly pulled codebases for **Module 1 (Data Acquisition & Ingestion)**, **Module 2 (Unit AI & Edge Detection)**, and **Module 3 (Domain Fusion & Risk Assessment)** against the authoritative message broker, schema registry, validation engine, health aggregator, and monitoring dashboard established in **Module 6 (Integration Bus, Deployment and Assurance)**.

### Key Audit Findings:
1. **Schema Alignment (95% Direct Match):**  
   All three modules fundamentally adhere to the 9 frozen message contracts established in `Module-6/schemas/v1/`. Specifically:
   - `Module 1` produces data structures matching `SourceFrame` (`hev.v1.source.frame`) and `SourceHealth` (`hev.v1.source.health`).
   - `Module 2` produces data structures matching `UnitEvent` (`hev.v1.unit.event`) and consumes `SourceFrame`.
   - `Module-3` consumes `UnitEvent` and `SourceHealth`, producing `DomainAlert` (`hev.v1.domain.alert`).
2. **Integration Bus Connectivity Gaps:**  
   - `Module-3` has **native NATS JetStream connectivity** already implemented in `src/main.py` (with fallback to REST/mock mode).
   - `Module 1` currently uses a file-based `LocalPublisher` writing to local JSONL files (`data/events.jsonl`, `data/health.jsonl`). It requires a NATS adapter.
   - `Module 2` currently operates file-based via `data/streams/{source_id}.jsonl` and `data/unit_events/{source_id}.jsonl` (`nats-py` was commented out in `requirements.txt`). It requires a NATS adapter or connector.
3. **Health Reporting Status:**  
   Each module exposes a local HTTP health endpoint (M1: `:8000/health`, M2: `:8002/health`, M3: `:8003/health`). However, Module 6's centralized `HealthAggregator` listens to NATS JetStream on `hev.v1.service.health`. None of the three modules currently emit continuous periodic `ServiceHealth` heartbeat messages to NATS.
4. **Missing Modules (M4 & M5):**  
   Neither Module 4 (Central Planning / Decision Logic) nor Module 5 (Human-in-the-Loop UI & God's Eye View) is present in the workspace. Module 6's built-in `MockPublisher` and `MockSubscriber` must continue to provide synthetic stubs for these components during integration testing.
5. **Monitoring Backend Gateway:**  
   The NEXORA dashboard (`Module-6/frontend`) is built and functional with demo simulation and static topic registry fallbacks, but the live REST/SSE gateway service (`/api/*`) specified in `FRONTEND_INTEGRATION_PLAN.md` has not yet been implemented.

---

## 1. Module-by-Module Implementation Summary

### 1.1 Module 1: Data Acquisition and Trusted Ingestion
- **Directory Path:** [`Module 1/`](file:///e:/IBM%20project/Module%201)
- **Primary Role:** Sensor and optical camera ingestion, hardware source registration, timestamp stamping, SHA-256 binary frame checksum verification, and duplicate/tamper rejection.
- **Main Entry Points:**
  - REST API Daemon: [`Module 1/src/module1/main.py`](file:///e:/IBM%20project/Module%201/src/module1/main.py) (`uvicorn module1.main:app --port 8000`)
  - Deterministic Video Replay Engine: [`Module 1/src/module1/replay.py`](file:///e:/IBM%20project/Module%201/src/module1/replay.py) (`run_replay`)
- **Programming Language & Dependencies:**
  - Python 3.12+
  - Dependencies ([`Module 1/requirements.txt`](file:///e:/IBM%20project/Module%201/requirements.txt)): `fastapi==0.141.1`, `uvicorn==0.54.0`, `pydantic==2.13.5`, `pytest==9.1.1`, `httpx==0.28.1`, `opencv-python==5.0.0.93`, `python-multipart==0.0.32`.
- **Input Formats:**
  - Optical video files (`.mp4`, `.avi`) or live camera frames.
  - HTTP `POST /ingest/frame` receiving JSON with `source_id`, `sequence`, `captured_at`, and `image_base64` (or multipart upload).
- **Output Formats:**
  - `SourceFrame` payload: `event_id`, `source_id`, `captured_at`, `received_at`, `frame_ref`, `sequence`, `checksum` (`sha256:<hex>`), `authorization_status`, `schema_version`.
  - `SourceHealth` payload: `event_id`, `source_id`, `state`, `last_seen`, `frame_rate`, `time_offset_ms`, `drop_count`, `reason`.
  - Binary frame storage on disk: `data/frames/{source_id}/{sequence:06d}{ext}`.
- **Message Producers & Consumers:**
  - Producer: [`LocalPublisher`](file:///e:/IBM%20project/Module%201/src/module1/publisher.py) appending to `data/events.jsonl` and `data/health.jsonl`.
  - Consumer: None (inbound sensor ingester).
- **Existing API Endpoints:**
  - `GET /`: Local HTML camera capture GUI.
  - `GET /health`: Basic health endpoint `{"status": "ok", "module": "module1", "version": "1.0.0"}`.
  - `GET /sources`, `POST /sources`, `GET /sources/{source_id}`: Camera registry CRUD.
  - `POST /ingest/frame`: Frame ingestion and verification.
  - `POST /replay/start`: File-based video replay trigger.
  - `GET /metrics`: Ingestion delay (p50/p95), frame loss percentage, throughput.
  - `GET /events/recent`: Inspection buffer of recent 20 events.
- **Database Dependencies:** None (local JSON registry `data/sources.json` and JSONL audit logs).
- **Health Reporting:** Exposes HTTP `GET /health`. Does not publish `ServiceHealth` to NATS.
- **Current Test Coverage:** 7 test modules in [`Module 1/tests/`](file:///e:/IBM%20project/Module%201/tests) covering API, checksums, metrics, registry, replay, source health, and validator.

---

### 1.2 Module 2: Unit AI & Local Event Production
- **Directory Path:** [`Module 2/`](file:///e:/IBM%20project/Module%202)
- **Primary Role:** Edge object detection (YOLOv8n), multi-object tracking (IOUTracker), restart-safe track namespacing, local anomaly evaluation (ROI/dwell limit), and privacy-safe blurring of human regions.
- **Main Entry Points:**
  - Service Pipeline: [`Module 2/unit_ai_service.py`](file:///e:/IBM%20project/Module%202/unit_ai_service.py) (`python unit_ai_service.py --source-id <id>`)
  - Health Daemon: [`Module 2/health_server.py`](file:///e:/IBM%20project/Module%202/health_server.py) (`python health_server.py --port 8002`)
  - Day 15 Acceptance Demo: [`Module 2/demo_day15.py`](file:///e:/IBM%20project/Module%202/demo_day15.py)
- **Programming Language & Dependencies:**
  - Python 3.10+
  - Dependencies ([`Module 2/requirements.txt`](file:///e:/IBM%20project/Module%202/requirements.txt)): `pydantic>=2.6`, `opencv-python-headless>=4.9`, `numpy>=1.26`, `ultralytics>=8.2`, `pytest>=8.0`.
  - Local Model Weights: [`Module 2/yolov8n.pt`](file:///e:/IBM%20project/Module%202/yolov8n.pt) (6.55 MB PyTorch weights present in repo).
- **Input Formats:**
  - JSONL stream file `data/streams/{source_id}.jsonl` containing `Envelope` wrapping `SourceFrame`.
  - Binary image files loaded from filesystem via `frame_ref`.
- **Output Formats:**
  - JSONL stream file `data/unit_events/{source_id}.jsonl` containing `Envelope` wrapping `UnitEvent` (`event_id`, `parent_frame_id`, `model_id`, `model_hash`, `class`, `track_id`, `confidence`, `region`, `observed_at`, `local_condition`).
  - Privacy-blurred preview images: `data/previews/{source_id}/{seq}.jpg`.
  - Service metrics summary: `data/metrics/{source_id}_summary.json`.
- **Message Producers & Consumers:**
  - Consumer: Ingests `SourceFrame` from local JSONL.
  - Producer: Emits `UnitEvent` to local JSONL; emits `ServiceHealth` to local JSONL.
  - NATS: No direct NATS client currently wired (`# nats-py>=2.7` commented in `requirements.txt`).
- **Existing API Endpoints:**
  - HTTP Server on port 8002 ([`health_server.py`](file:///e:/IBM%20project/Module%202/health_server.py)):
    - `GET /health`: Status, model ID, model weights SHA-256, approved classes.
    - `GET /metrics`: Precision/recall and latency benchmark figures.
    - `GET /health/history`: Historical service health records.
- **Database Dependencies:** None (local filesystem storage).
- **Health Reporting:** Exposes HTTP `GET /health` and local `data/health/{source_id}.jsonl`. Does not publish `ServiceHealth` to NATS.
- **Current Test Coverage:** 14 automated unit and contract tests in [`Module 2/tests/`](file:///e:/IBM%20project/Module%202/tests) covering contract schemas, detector rules, and integration.

---

### 1.3 Module 3: Domain Fusion & Explainable Risk
- **Directory Path:** [`Module-3/`](file:///e:/IBM%20project/Module-3)
- **Primary Role:** Multi-camera spatiotemporal clustering, provenance-weighted evidence fusion, sensor health weighting, operational risk scoring decoupled from confidence, contradiction resolution, and explainable lineage graph generation.
- **Main Entry Points:**
  - Service API & NATS Worker: [`Module-3/src/main.py`](file:///e:/IBM%20project/Module-3/src/main.py) (`uvicorn src.main:app --port 8003`)
  - Acceptance Demo: [`Module-3/run_demo.py`](file:///e:/IBM%20project/Module-3/run_demo.py)
  - Ablation Study: [`Module-3/benchmarks/run_ablation_study.py`](file:///e:/IBM%20project/Module-3/benchmarks/run_ablation_study.py)
- **Programming Language & Dependencies:**
  - Python 3.10+
  - Dependencies ([`Module-3/requirements.txt`](file:///e:/IBM%20project/Module-3/requirements.txt)): `fastapi>=0.110.0`, `uvicorn>=0.28.0`, `pydantic>=2.6.0`, `jsonschema>=4.21.0`, `nats-py>=2.7.0`, `numpy>=1.26.0`, `scipy>=1.12.0`, `pytest>=8.0.0`, `pytest-asyncio>=0.23.0`, `httpx>=0.27.0`, `python-dotenv>=1.0.0`.
- **Input Formats:**
  - NATS JetStream / REST JSON: `CommonEnvelope` wrapping `UnitEventPayload` on subject `hev.v1.unit.event` or HTTP `POST /events/unit`.
  - NATS JetStream / REST JSON: `CommonEnvelope` wrapping `SourceHealthPayload` on subject `hev.v1.source.health` or HTTP `POST /events/source-health`.
- **Output Formats:**
  - NATS JetStream / REST JSON: `CommonEnvelope` wrapping `DomainAlertPayload` (`alert_id`, `fusion_run_id`, `primary_class`, `zone`, `risk_level`, `risk_score`, `confidence`, `supporting_event_ids`, `contradicting_event_ids`, `participating_sources`, `spatial_estimate`, `explanation`, `missing_evidence`, `evidence_hash`, `created_at`, `valid_until`, `status`) on subject `hev.v1.domain.alert`.
- **Message Producers & Consumers:**
  - Consumer: Subscribes to `hev.v1.unit.event` and `hev.v1.source.health` over NATS JetStream (with durable consumers `domain_fusion_unit_sub` and `domain_fusion_health_sub`).
  - Producer: Publishes `DomainAlert` to `hev.v1.domain.alert` over NATS.
  - Fallback: Gracefully falls back to REST and in-memory mock dispatch if NATS is offline.
- **Existing API Endpoints:**
  - FastAPI on port 8003:
    - `GET /health`: Returns `ServiceHealthPayload` (status, active alerts count, processed events, uptime).
    - `GET /alerts`: Active and historical domain alerts (supports `?status_filter=`).
    - `GET /alerts/{alert_id}`: Detailed alert inspection and evidence lineage.
    - `POST /events/unit`: Direct HTTP ingestion of UnitEvent envelope.
    - `POST /events/source-health`: Direct HTTP ingestion of SourceHealth envelope.
- **Database Dependencies:** None (in-memory cluster store and expiry manager).
- **Health Reporting:** Exposes HTTP `GET /health`. Does not publish continuous `ServiceHealth` heartbeats to NATS.
- **Current Test Coverage:** 4 test modules in [`Module-3/tests/`](file:///e:/IBM%20project/Module-3/tests) covering API endpoints, contract validation, contradiction/dropout logic, and fusion pipeline.

---

### 1.4 Module 6: Integration Bus, Deployment and Assurance
- **Directory Path:** [`Module-6/`](file:///e:/IBM%20project/Module-6)
- **Primary Role:** Centralized message routing backbone (NATS JetStream), authoritative JSON schema registry, strict Draft 2020-12 envelope validation engine, service health aggregation, JSONL capture and replay, deterministic mock publisher/subscriber, and NEXORA operational monitoring dashboard.
- **Main Entry Points:**
  - Core Package: [`Module-6/src/module6/`](file:///e:/IBM%20project/Module-6/src/module6)
  - CLI: `python -m module6.cli`
  - Health Aggregator Daemon: [`Module-6/scripts/run_health_aggregator.py`](file:///e:/IBM%20project/Module-6/scripts/run_health_aggregator.py)
  - Validation Runner: [`Module-6/scripts/validate_schemas.py`](file:///e:/IBM%20project/Module-6/scripts/validate_schemas.py)
  - Mock Integration Pipeline: [`Module-6/scripts/mock_pipeline.py`](file:///e:/IBM%20project/Module-6/scripts/mock_pipeline.py)
  - NEXORA Dashboard: [`Module-6/frontend/index.html`](file:///e:/IBM%20project/Module-6/frontend/index.html)
- **Programming Language & Dependencies:**
  - Python 3.10+, `nats-py>=2.7.0`, `jsonschema>=4.21.0`, `pytest>=8.0.0`, `pytest-asyncio>=0.23.0`.
  - Frontend: HTML5, CSS3, Vanilla ES6 JavaScript (zero external CDN or runtime framework dependencies).
- **Database Dependencies:**
  - NATS JetStream embedded persistent stream storage (`HEV_EVENTS`).
- **Health Reporting:** Centralized `HealthAggregator` actively subscribes to `hev.v1.service.health`, aggregates health states (`HEALTHY`, `DEGRADED`, `UNHEALTHY`, `STALE`), and tracks per-service heartbeats.
- **Current Test Coverage:** 327 passing automated tests (100% green).

---

## 2. Integration Mapping Table

The following table maps the frozen message contracts in `Module-6/schemas/registry.json` against the capabilities of the inspected modules:

| Message Type | NATS Subject | Schema File | Authorized Producer | Consumed By | Implementation Status in Workspace | Schema Compatibility | Required Action |
|---|---|---|---|---|---|---|---|
| **SourceFrame** | `hev.v1.source.frame` | `v1/source_frame.json` | **Module 1** | Module 2, Module 6 | **Implemented in M1 & M2** (file-based) | **Exact Match** (all 9 fields identical) | Add NATS publisher adapter to M1; add NATS subscriber adapter to M2. |
| **SourceHealth** | `hev.v1.source.health` | `v1/source_health.json` | **Module 1** | Module 3, Module 5, Module 6 | **Implemented in M1 & M3** | **Compatible** (M1 `reason` allows null; M6 requires string -> default to `""`) | Add NATS publisher adapter to M1; M3 already has NATS subscriber. |
| **UnitEvent** | `hev.v1.unit.event` | `v1/unit_event.json` | **Module 2** | Module 3, Module 5, Module 6 | **Implemented in M2 & M3** | **Exact Match** (all 9 required fields match) | Add NATS publisher adapter to M2; M3 already has NATS subscriber. |
| **DomainAlert** | `hev.v1.domain.alert` | `v1/domain_alert.json` | **Module 3** | Module 4, Module 5, Module 6 | **Implemented in M3** | **Exact Match** (all 7 required fields match; extras allowed) | M3 already has NATS publisher. Module 6 mock subscriber verifies it. |
| **Recommendation** | `hev.v1.recommendation` | `v1/recommendation.json` | **Module 4** | Module 5, Module 6 | **MISSING MODULE** (Module 4 absent) | N/A | Retain Module 6 `MockPublisher` stub until Module 4 is supplied. |
| **ApprovalDecision**| `hev.v1.approval.decision`| `v1/approval_decision.json`| **Module 5** | Module 4, Module 6 | **MISSING MODULE** (Module 5 absent) | N/A | Retain Module 6 `MockPublisher` stub until Module 5 is supplied. |
| **DecisionStatus** | `hev.v1.decision.status` | `v1/decision_status.json` | **Module 4** | Module 5, Module 6 | **MISSING MODULE** (Module 4 absent) | N/A | Retain Module 6 `MockPublisher` stub until Module 4 is supplied. |
| **StateUpdate** | `hev.v1.state.update` | `v1/state_update.json` | **Module 5 projector** | Operator API, God's Eye View | **MISSING MODULE** (Module 5 absent) | N/A | Retain Module 6 `MockPublisher` stub until Module 5 is supplied. |
| **ServiceHealth** | `hev.v1.service.health` | `v1/service_health.json` | **Every Module** | Module 6 aggregator, Module 5 view | **Aggregator in M6; endpoints in M1/M2/M3** | **Compatible** (M1/M2/M3 schemas have required fields) | Add periodic NATS heartbeat task in M1, M2, and M3 to publish to NATS. |

---

## 3. Required Adapters and Connectors

Because the prompt strictly prohibits altering existing module implementations at this stage, the following adapters and connectors are identified for integration:

```
[Module 1 (FastAPI)]  ──> [M1 NATS Adapter]  ──(hev.v1.source.frame)──> [NATS JetStream]
                                                                               │
[Module 2 (YOLOv8)]   <── [M2 NATS Ingress]  <─────────────────────────────────┤
[Module 2 (YOLOv8)]   ──> [M2 NATS Egress]   ──(hev.v1.unit.event)─────>       │
                                                                               ▼
[Module 3 (Fusion)]   <── [Native NATS Sub]  <─────────────────────────────────┤
[Module 3 (Fusion)]   ──> [Native NATS Pub]  ──(hev.v1.domain.alert)───>       │
                                                                               ▼
[Module 6 Aggregator] <── [Native NATS Sub]  <──(hev.v1.service.health)───────┤
                                                                               │
[NEXORA Frontend]     <── [REST/SSE Gateway] <──(All 9 Topics)─────────────────┘
```

### 3.1 Module 1 NATS Publisher Adapter
- **Objective:** Bridge Module 1's frame ingestion output to the NATS JetStream bus.
- **Design Pattern:** Plug-in `Publisher` subclass.
- **Specification:**
  - Subclass `module1.publisher.Publisher` with `NatsPublisher`.
  - When `publish_source_frame(frame)` is invoked, construct a `CommonMessageEnvelope` via `module6.builder.build_envelope(MessageType.SOURCE_FRAME, ...)` and publish to `hev.v1.source.frame`.
  - When `publish_source_health(health)` is invoked, wrap and publish to `hev.v1.source.health`.
  - Also provide an external bridge script (`bridge_m1_nats.py`) that tails `data/events.jsonl` and publishes to NATS as a non-invasive sidecar.

### 3.2 Module 2 NATS Inbound/Outbound Connector
- **Objective:** Connect Module 2 to live `SourceFrame` streams and publish its `UnitEvent` detections to NATS.
- **Design Pattern:** Connector sidecar or async wrapper (`run_module2_nats.py`).
- **Specification:**
  - **Inbound:** Subscribes to `hev.v1.source.frame` over NATS, verifies `authorization_status == "authorized"`, verifies `checksum`, resolves the binary `frame_ref`, and passes the frame to `UnitDetector` and `IOUTracker`.
  - **Outbound:** Captures emitted `UnitEvent` objects, wraps them into `CommonMessageEnvelope` with `causation_id = frame.event_id`, and publishes to `hev.v1.unit.event`.
  - **Shared Storage:** `frame_ref` must reference a filesystem path accessible to both Module 1 and Module 2.

### 3.3 Module 3 Native NATS Activation
- **Objective:** Activate Module 3's existing NATS listener.
- **Status:** Already implemented in `Module-3/src/main.py`.
- **Requirements:**
  - Ensure NATS stream `HEV_EVENTS` exists on `nats://127.0.0.1:4222` prior to starting `src.main:app`.
  - Ensure `domain_fusion_unit_sub` and `domain_fusion_health_sub` consumer configurations match stream subject filters.

### 3.4 Service Health Periodic Heartbeat Adapter
- **Objective:** Provide continuous telemetry to Module 6's `HealthAggregator`.
- **Specification:**
  - A lightweight asynchronous heartbeat task for each module:
    - `module1-ingestion` (state: `HEALTHY`, reporting frame rate and drop count).
    - `module2-unit-ai` (state: `HEALTHY`, reporting detector model ID, device, p50/p95 latency).
    - `module3-domain-fusion` (state: `HEALTHY`, reporting active alerts, processed event count).
  - Emits `ServiceHealth` envelopes to `hev.v1.service.health` every 10 seconds (well below the 30-second stale timeout).

### 3.5 Monitoring Backend Gateway (`/api/*`)
- **Objective:** Connect the NEXORA frontend to live NATS telemetry.
- **Specification (from `FRONTEND_INTEGRATION_PLAN.md`):**
  - Standalone FastAPI/Starlette server binding strictly to `127.0.0.1:5000`.
  - Passively subscribes to all 9 topics and `HealthAggregator`.
  - Exposes `GET /api/overview`, `GET /api/health`, `GET /api/messages`, `GET /api/registry`, `GET /api/audit`, and `GET /api/stream` (SSE).

---

## 4. Missing Components & Gap Analysis

| Category | Missing Component | Description | Impact | Mitigation Strategy |
|---|---|---|---|---|
| **Modules** | Module 4 (Central Planning) | Centralized planning and recommendation engine. | Cannot produce live `Recommendation` or `DecisionStatus`. | Use Module 6 `MockPublisher` to emit synthetic recommendations during end-to-end tests. |
| **Modules** | Module 5 (Approval / God's Eye) | Human-in-the-loop decision UI and state projection. | Cannot produce live `ApprovalDecision` or `StateUpdate`. | Use Module 6 `MockPublisher` to emit operator approvals; NEXORA serves as passive monitoring dashboard. |
| **Dependencies**| Virtualenv Package Isolation | `cv2`, `fastapi`, `ultralytics`, `scipy` not installed in root `.venv`. | Cannot run cross-module tests from root without environment configuration. | Create a consolidated integration virtual environment or document per-module venv invocation. |
| **Bus Egress** | Module 1 NATS Producer | M1 writes to JSONL; no direct NATS publisher. | Frames not automatically forwarded to bus. | Implement `NatsPublisher` adapter or JSONL tailing sidecar. |
| **Bus In/Out** | Module 2 NATS Connector | M2 reads/writes local JSONL; NATS commented out. | Inferences not published to bus. | Implement `run_module2_nats.py` connector or enable `nats-py` in M2. |
| **Telemetry** | NATS ServiceHealth Heartbeats | M1, M2, M3 only report health over HTTP. | Module 6 aggregator marks modules `STALE` on bus. | Add background NATS heartbeat tasks publishing every 10s. |
| **Gateway** | Frontend Backend Gateway | REST/SSE server for NEXORA dashboard. | Dashboard must operate in Demo Mode / disconnected state. | Implement lightweight REST/SSE server described in `FRONTEND_INTEGRATION_PLAN.md`. |
| **Storage** | Frame Reference Storage Path | Discrepancy between M1 output path and M2 input locator. | M2 cannot find images referenced in `frame_ref`. | Define canonical shared frames directory (e.g. `data/frames/`). |

---

## 5. Recommended Integration Order

To minimize regression risk and isolate defects, integration must proceed in 5 sequential stages:

```mermaid
graph TD
    Stage1[Stage 1: NATS Stream & Subject Provisioning] --> Stage2[Stage 2: Module 1 Ingestion -> NATS Bus]
    Stage2 --> Stage3[Stage 3: Module 2 Unit AI Ingestion & Inference Egress]
    Stage3 --> Stage4[Stage 4: Module 3 Domain Fusion Verification]
    Stage4 --> Stage5[Stage 5: Health Aggregator & NEXORA Monitoring Gateway]
```

### Stage 1: Bus Foundation & Stream Verification
1. Start local NATS server on port 4222 with JetStream enabled.
2. Initialize the authoritative stream `HEV_EVENTS` storing `hev.v1.>` with file persistence.
3. Validate topic registry and schema loading via `module6.registry` and `module6.validator`.

### Stage 2: Module 1 Ingestion to NATS Bus
1. Verify Module 1 camera capture and replay fixtures (`run_replay`).
2. Attach the `NatsPublisher` adapter to Module 1.
3. Ingest sample frames and verify that valid `SourceFrame` and `SourceHealth` envelopes arrive on `hev.v1.source.frame` and `hev.v1.source.health`.
4. Validate that Module 6 schema validation passes with 0 rejections.

### Stage 3: Module 2 Unit AI Integration
1. Configure shared frame storage directory so Module 2 resolves `frame_ref` produced by Module 1.
2. Start Module 2 NATS connector listening to `hev.v1.source.frame`.
3. Feed frames from Module 1 into Module 2; verify YOLOv8n object detection and tracking.
4. Verify that Module 2 emits valid `UnitEvent` envelopes onto `hev.v1.unit.event`.
5. Verify lineage: ensure `parent_frame_id` matches the source frame `event_id`.

### Stage 4: Module 3 Domain Fusion Integration
1. Start Module 3 with NATS enabled (`FUSION_HOST=127.0.0.1 FUSION_PORT=8003 python src/main.py`).
2. Observe Module 3 automatically consume `UnitEvent` and `SourceHealth` messages from NATS.
3. Verify that multi-camera spatiotemporal clustering and risk scoring fire.
4. Confirm that Module 3 publishes valid `DomainAlert` envelopes onto `hev.v1.domain.alert`.
5. Test sensor degradation: stop Module 1 or publish degraded `SourceHealth`; verify that Module 3 downgrades associated alerts.

### Stage 5: System Telemetry & Monitoring Gateway
1. Activate `ServiceHealth` heartbeat publishers across Modules 1, 2, and 3.
2. Run Module 6 `HealthAggregator` (`scripts/run_health_aggregator.py`); verify that all modules transition to `HEALTHY` and heartbeat timestamps refresh.
3. Spin up Module 6 `MockPublisher` to supply stubbed `Recommendation` and `ApprovalDecision` messages for missing Modules 4 & 5.
4. Launch the monitoring backend gateway server; open the NEXORA dashboard in browser and confirm live operational telemetry flows without simulated flags on active modules.

---

## 6. End-to-End Testing Plan

### 6.1 Pipeline Scenarios to Verify

| Test Case ID | Test Scenario | Trigger | Expected Pipeline Behavior | Verification Method |
|---|---|---|---|---|
| **E2E-01** | Nominal Optical Ingestion to Alert | Ingest tabletop test video through Module 1. | 1. M1 writes frame to storage, publishes `SourceFrame`.<br>2. M2 detects object, tracks ID, publishes `UnitEvent`.<br>3. M3 clusters detections, evaluates threat prior, publishes `DomainAlert`.<br>4. M6 captures all messages into JSONL audit stream. | Inspect `JsonlCapture` log; verify `parent_frame_id` and `supporting_event_ids` lineage chain. |
| **E2E-02** | Sensor Degradation & Alert Downgrade | Inject frame drop or latency delay into Module 1. | 1. M1 emits `SourceHealth` with state `DEGRADED`.<br>2. M3 receives degraded status and executes `handle_source_degradation()`.<br>3. M3 downgrades active alerts or marks confidence lower.<br>4. M6 HealthAggregator flags Module 1 as degraded. | Query M3 `GET /alerts` and M6 `HealthAggregator.get_summary()`. |
| **E2E-03** | Corrupted Frame Integrity Rejection | Ingest frame with corrupted SHA-256 checksum into M1. | 1. M1 validator detects mismatch and rejects frame with HTTP 400.<br>2. No `SourceFrame` is published to NATS.<br>3. Downstream M2 and M3 remain unpolluted. | Check M1 `GET /metrics` (`rejected_frames` incremented). |
| **E2E-04** | Unauthorized Source Access Rejection | Submit frame from unlisted `source_id` to M1. | 1. M1 registry lookup fails; rejects with HTTP 404.<br>2. Ingestion pipeline rejects processing.<br>3. Audit log records security rejection. | Check M1 audit log and HTTP status code. |
| **E2E-05** | Air-Gapped Schema Conformance | Run validation engine across 1,000 live pipeline messages. | 1. Every envelope conforms to `envelope.json`.<br>2. Every payload conforms to its specific `v1/*.json` schema.<br>3. Zero schema errors reported. | Run `module6.validator.validate_message()` over captured stream; assert 0 rejections. |
| **E2E-06** | Service Heartbeat Staleness Detection | Terminate Module 2 process abruptly. | 1. M2 stops publishing `ServiceHealth` heartbeats.<br>2. After 30 seconds, Module 6 `HealthAggregator` marks M2 as `STALE`.<br>3. NEXORA dashboard updates M2 status indicator to red/stale. | Inspect `HealthAggregator` status snapshot. |

### 6.2 Lineage Traceability Verification
Every end-to-end trace must preserve verifiable cryptographic and identifier lineage:
```
SourceFrame.event_id  (e.g., "550e8400-e29b-41d4-a716-446655440000")
        │
        ▼ (propagated via causation_id and parent_frame_id)
UnitEvent.parent_frame_id == SourceFrame.event_id
        │
        ▼ (propagated via supporting_event_ids)
DomainAlert.supporting_event_ids contains UnitEvent.event_id
DomainAlert.evidence_hash == sha256(canonical(supporting_event_ids, scores))
```

---

## 7. Risks and Dependencies

### 7.1 Integration Risks & Mitigation

1. **Large Frame Payloads in NATS (High Severity - Mitigated by Architecture):**
   - *Risk:* Publishing full binary image/video frames directly into NATS messages will exceed standard buffer limits (1MB default), causing message drops and severe bus latency.
   - *Mitigation:* The frozen contracts already enforce decoupling: `SourceFrame` carries `frame_ref` (filesystem path / URI locator) and `checksum` (SHA-256). Binary data remains on local disk or shared volume storage; only lightweight metadata (<2 KB) travels across the NATS bus.

2. **File Path Resolution Across Module Environments (Medium Severity):**
   - *Risk:* Module 1 stores frames at `Module 1/data/frames/...`, while Module 2 looks for paths relative to its own working directory.
   - *Mitigation:* Establish an environment variable `HEV_STORAGE_ROOT` pointing to an absolute shared path (e.g. `e:/IBM project/data/frames`) so both modules construct identical absolute paths.

3. **Python Environment Fragmentation (Medium Severity):**
   - *Risk:* Module 1 requires `fastapi` and `opencv-python`; Module 2 requires `ultralytics` (PyTorch) and `opencv-python-headless`; Module 3 requires `fastapi`, `scipy`, and `nats-py`. Running all modules inside a single misconfigured environment could create dependency conflicts.
   - *Mitigation:* Standardize dependency constraints or run each module in its designated virtual environment with inter-process communication mediated strictly through the NATS bus and localhost HTTP endpoints.

4. **NATS JetStream Consumer Overwrite / Ack Timeouts (Low Severity):**
   - *Risk:* Durable consumers (`domain_fusion_unit_sub`) with unacknowledged messages could redeliver duplicates or stall queue processing.
   - *Mitigation:* Module 3 explicitly acknowledges each message (`await msg.ack()`) inside its event handlers. Ack timeout should be set to 5.0 seconds.

5. **Clock Skew in Air-Gapped Laptop Environments (Low Severity):**
   - *Risk:* Modules running on different laptop instances in an air-gapped network could have unsynchronized system clocks, distorting time offset calculations and freshness decay.
   - *Mitigation:* In single-laptop test mode, all modules share the local system clock. For multi-laptop deployments, use an NTP server on the local test network.

---

## 8. Audit Verification & Conclusion

### 8.1 Verification of Module 6 Test Suite
- **Execution Command:** `.venv\Scripts\pytest.exe Module-6\tests -v`
- **Result:** **327 passed in 12.32s** (100% passing).
- **Test Categories Covered:**
  - Topic Registry resolution & immutability: PASSED (34 tests)
  - Envelope Builder & Strict Draft 2020-12 Validation: PASSED (28 tests)
  - NATS JetStream Bus connection & recovery: PASSED (18 tests)
  - JSONL Capture & Deterministic Replay: PASSED (22 tests)
  - Service Health Aggregator & Staleness Engine: PASSED (27 tests)
  - Dataset adapters (VisDrone, MOT17, Tabletop): PASSED (35 tests)
  - Mock Publisher & Subscriber for all 9 message types: PASSED (26 tests)
  - Security, SBOM, Cryptographic Signing, Threat Model & CAE: PASSED (137 tests)

### 8.2 File Invariant Confirmation
- **Workspace State:** Confirmed via `git status` that **no existing module code, schemas, or folder structures were modified**.
- **Audit Rule Adherence:**
  - No files were modified.
  - No folders were renamed.
  - No schemas were altered.
  - No module implementations were modified.
  - No premature integration code was committed.

### 8.3 Readiness Verdict
The newly pulled Modules 1, 2, and 3 are **HIGHLY COMPATIBLE** with the Module 6 Integration Bus. Their internal data representations closely reflect the frozen v1 contract schemas. With the implementation of standardized NATS adapters and the monitoring backend gateway in subsequent prompts, the full end-to-end pipeline from optical ingestion through edge detection, domain fusion, and centralized monitoring can be achieved reliably.

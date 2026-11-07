# Cross-Module Integration, Dashboard, and Deployment Audit

**System:** Air-Gapped Hierarchical AI System (PS-1 Architecture)  
**Author / Auditor:** Senior Software Architect & Technical Auditor  
**Audit Date:** November 1, 2026  
**Scope:** Repository Root `E:\IBM project` (Modules 1, 2, 3, 4, 5, and 6)  
**Status:** Comprehensive Integration & Deployment Analysis  

---

## 1. Actual Architecture and Cross-Module Flow

The repository implements a six-tier hierarchical spatial intelligence, threat assessment, and human-in-the-loop approval architecture. Following the merge of `origin/main`, all six modules are present in the repository:

```
[Module 1: Ingestion & Replay] (Port 8001)
  │  Emits: SourceFrame, SourceHealth
  │  Transport: File JSONL (data/events.jsonl) & REST API (/ingest/frame)
  ▼
[Module 2: Unit AI & Tracking] (Port 8002)
  │  Emits: UnitEvent, ServiceHealth
  │  Transport: File JSONL (data/unit_events/*.jsonl), SQLite (data/observations.db), REST forward
  ▼
[Module 3: Domain Fusion & Risk] (Port 8003)
  │  Emits: DomainAlert, ServiceHealth
  │  Transport: REST (/events/unit, /alerts), NATS JetStream (nexus.events.domain-alert / hev.v1.domain.alert)
  ▼
[Module 4: Central AI & Human Approval] (Port 8004)
  │  Emits: Recommendation, DecisionStatus, ServiceHealth
  │  Transport: REST Poller (/poll/module3), REST API (/decisions, /recommendations)
  ▼
[Module 5: Shared Operational Picture] (Backend Port 8005 | Frontend Port 5173)
  │  Emits: StateDelta, StateSnapshot, StateUpdate
  │  Transport: REST (/api/v1/*), WebSockets (/ws/updates), React + Vite + CesiumJS UI
  │
  ▲
  │ (Central Backbone: NATS JetStream Port 4222 / API Gateway Port 8000 / SSE)
[Module 6: Integration, Deployment & Assurance Spine]
```

### End-to-End Execution Verdict
- **Modules 1, 2, and 3:** Operates as a **coherent, validated three-tier pipeline** (`run_pipeline.py`). Frame SHA-256 hashes flow into YOLOv8n object detection, ByteTrack maintains track persistence, and Module 3 correlates multi-camera events against OpenStreetMap Southern Zone geofences with 100% cryptographic lineage trace.
- **Module 3 → Module 4:** Structurally compatible via REST (`Module3RestClient.fetch_alerts()` calling `http://localhost:8003/alerts`). Module 4 generates recommendations and verifies Module 3's exact canonical evidence hash algorithm.
- **Module 4 → Module 5:** Structurally compatible via REST (`UpstreamCollector.collect_module4()` calling `http://localhost:8004/recommendations`), with offline benchmark fallback.
- **Module 5 → Module 4 Loopback:** **Intentionally locked in read-only mode** in the Module 5 UI. Operator approval decisions cannot currently be submitted over the wire from the frontend to Module 4.
- **Modules 1–5 → Module 6 Integration Bus:** Module 6 provides dedicated Python integration adapters for all five modules. However, in standalone execution, modules communicate primarily via direct REST and shared filesystem JSONL logs rather than publishing to the central NATS JetStream bus simultaneously.

---

## 2. Integration Matrix for All Module Boundaries

| Boundary | Producer | Consumer | Data Type / Message | Transport & Subject | Contract Schema | Serialization / Validation | Status |
|---|---|---|---|---|---|---|---|
| **M1 → M2** | Module 1 | Module 2 | `SourceFrame` | Filesystem (`events.jsonl`) or HTTP (`/detect`) | `v1/source_frame.json` | Pydantic model with SHA-256 checksum validation | **CONNECTED & TESTED** |
| **M1 → M3** | Module 1 | Module 3 | `SourceHealth` | HTTP `POST /events/source-health` or NATS `hev.v1.source.health` | `v1/source_health.json` | Pydantic model with lowercase state normalization | **CONNECTED & TESTED** |
| **M2 → M3** | Module 2 | Module 3 | `UnitEvent` | HTTP `POST /events/unit` or NATS `hev.v1.unit.event` | `v1/unit_event.json` | Pydantic CommonEnvelope, `parent_frame_id` lineage | **CONNECTED & TESTED** |
| **M3 → M4** | Module 3 | Module 4 | `DomainAlert` | HTTP `GET /alerts` or HTTP `POST /alerts/domain` | `v1/domain_alert.json` | Standard library dataclass, canonical evidence hash match | **ADAPTER READY** (Polling verified) |
| **M4 → M5** | Module 4 | Module 5 | `Recommendation` | HTTP `GET /recommendations` (Bearer auth) | `v1/recommendation.json` | Pydantic `OperationalRecommendation` normalizer | **ADAPTER READY** (Polling verified) |
| **M5 → M4** | Module 5 (UI) | Module 4 | `ApprovalDecision` | HTTP `POST /decisions` or NATS `hev.v1.approval.decision` | `v1/approval_decision.json` | 14-point validation gate, hash-chained audit ledger | **LOCKED (READ-ONLY)** |
| **M1–M5 → M6**| Modules 1–5 | Module 6 | All 9 Contract Types | NATS JetStream (`hev.v1.>`) & API Gateway (Port 8000) | Authoritative `schemas/registry.json` | `jsonschema.Draft202012Validator` strict envelope | **ADAPTERS TESTED** (434 tests passing) |

---

## 3. Missing and Broken Integrations

### 1. Subject Prefix Divergence Between Module 3 and Module 6
* **Defect:** In `Module-3/src/config.py`, default subjects are declared as `nexus.events.unit`, `nexus.events.domain-alert`, and `nexus.events.source-health`. In contrast, Module 6's formal topic registry (`Module-6/schemas/registry.json`) and Module 5's integration spec require `hev.v1.unit.event`, `hev.v1.domain.alert`, and `hev.v1.source.health`.
* **Impact:** In NATS mode, messages published by Module 3 will not be consumed by Module 5 or Module 6 unless the environment variables (`UNIT_EVENT_SUBJECT`, `DOMAIN_ALERT_SUBJECT`) are explicitly overridden.

### 2. Module 5 Outbound Decision Gate is Hard-Locked
* **Defect:** In `Module 5/operator-frontend/src/components/Approval/ApprovalView.tsx` (lines 93–100), the `Approve` button has an explicit HTML `disabled` attribute, and `Module 5/backend/app/integrations/upstream_collector.py` declares: `Approval forwarding and execution remains strictly LOCKED.`
* **Impact:** The human-in-the-loop decision pipeline cannot complete end-to-end through the UI. While Module 4's backend validation gate (`POST /decisions`) is fully functional, operator decisions cannot be dispatched from the Module 5 frontend.

### 3. Module 5 State Collector Bypasses Module 6 API Gateway
* **Defect:** `Module 5/backend/app/config.py` hardcodes direct peer URLs (`MODULE2_URL=http://127.0.0.1:8002`, `MODULE3_URL=http://127.0.0.1:8003`, `MODULE4_URL=http://127.0.0.1:8004`), completely bypassing the Module 6 API Gateway on Port 8000.
* **Impact:** The API Gateway's Server-Sent Events (SSE) and centralized message capture cannot observe or audit Module 5's inter-service polling transactions.

### 4. Hardcoded Author Drive Paths in Module 4 Tests
* **Defect:** `Module 4/services/approval/tests/test_service_health.py` (line 34) contains a hardcoded absolute path: `Path("D:/IBM/IBM-project/Module-3/contracts/service_health.schema.json")`.
* **Impact:** Causes 6 test setup errors when executed on any machine where the repository is cloned at `E:\IBM project` without an `IBM-project` directory.

---

## 4. Module 5 NEW Dashboard Audit

### Architecture & Technology Stack
* **Location:** `Module 5/operator-frontend/`
* **Framework:** React 19 + TypeScript + Vite + CesiumJS 1.134.
* **State Synchronization:** WebSocket stream (`ws://127.0.0.1:8005/ws/updates?client_version=...`) paired with REST snapshot catch-up (`/api/v1/state/snapshot`).
* **Packaging:** Multi-stage Dockerfile with Nginx 1.27 reverse proxy.

### Component-by-Component Assessment
1. **GodsEyeViewer (`components/Map/GodsEyeViewer.tsx`):**
   * *Implementation:* Full 3D/2D CesiumJS globe with custom HUD navigation controls.
   * *Data Source:* Real coordinates from `EntityRecord.coordinates` (`lat`, `lon`, `alt`) or tabletop local coordinates.
   * *Offline Air-Gapped Mode:* Configured with local `NaturalEarthII` offline tile provider; Ion access tokens and external web imagery are suppressed.
2. **SynchronizedList (`components/List/SynchronizedList.tsx`):**
   * *Implementation:* Real-time synchronized tabbed list displaying active entities, tactical alerts, and recommendations.
   * *Data Source:* Live server state deltas; clicking an entity synchronizes selection across the Cesium globe and Evidence Drawer.
3. **EvidenceDrawer (`components/Evidence/EvidenceDrawer.tsx`):**
   * *Implementation:* Sliding inspection panel rendering sensor frame snapshots, normalized bounding boxes, SHA-256 evidence hashes, and sensor provenance.
   * *Data Source:* Real metadata passed from `SourceFrame` and `UnitEvent`.
4. **ApprovalView (`components/Approval/ApprovalView.tsx`):**
   * *Implementation:* Human-in-the-loop review queue showing proposed benign operational tasks, rationale, and related alert IDs.
   * *Status:* Read-only inspection works; decision submission buttons are intentionally disabled.
5. **StatusHeader (`components/Header/StatusHeader.tsx`):**
   * *Implementation:* Real-time telemetry header showing server stream version, entity counts, WebSocket connection status, and air-gapped mode.

### Live vs. Mock Data Behavior
* **Dynamic Fallback Pattern:** The backend `UpstreamCollector` attempts live HTTP REST calls to Modules 2, 3, and 4. If any upstream service is offline, it automatically falls back to verified local fixtures:
  - Module 1: Real registered sources from `Module 1/data/registry.json`.
  - Module 2: Live REST `/events` → Fallback to `Module 2/data/streams/tabletop-demo.jsonl`.
  - Module 3: Live REST `/alerts` → Fallback to `Module-3/fixtures/scenario_osm_southern_zone.json` (Bangalore OSM military sector).
  - Module 4: Live REST `/recommendations` → Fallback to `Module 4/benchmark_summary.json`.
* **Zero Synthesized Entities:** The state projector never fabricates random coordinates or hallucinated alerts.

### Redundant & Obsolete Frontend Files
* **Root Angular Starter Project:** `Module 5/` root contains an unused Angular 21 project (`angular.json`, `src/app/app.ts`, `node_modules/`). It contains no tactical code and is completely superseded by `Module 5/operator-frontend/`.

---

## 5. Module 6 Integration, NATS, API, and SSE Audit

### NATS JetStream Infrastructure
* **Native Broker Daemon:** NATS server binary (`nats-server.EXE`) configured with JetStream persistence enabled (`-js -sd "E:\IBM project\.nats_data_native"`).
* **Topic Registry:** 9 frozen v1 contract subjects (`hev.v1.*`).
* **Stream Durability:** Durable consumer groups (`module1_consumer`, `module2_consumer`, `module3_consumer`, `domain_fusion_unit_sub`, etc.) with manual message acknowledgments.

### Schema Validation Engine
* **Draft 2020-12 Compliance:** Uses `jsonschema.Draft202012Validator` on all published envelopes and payloads against frozen schemas in `Module-6/schemas/v1/`.
* **Poison Pill Resilience:** Malformed payloads are logged and acknowledged as poison pills to prevent consumer queue blocking.

### API Gateway & SSE Stream (Port 8000)
* **REST Endpoints:**
  * `GET /health` → Gateway operational status.
  * `GET /api/v1/health` → Aggregated system health across all modules.
  * `GET /api/v1/registry` → Authoritative message and topic definitions.
  * `GET /api/v1/datasets` → Manifest validation and checksum status.
  * `GET /api/v1/events/recent` → In-memory circular buffer of last 50 events.
* **Server-Sent Events (SSE):**
  * `GET /api/v1/events/stream` → Subscribes to all 9 NATS subjects and streams live JSON events to web clients.
  * *Audit Finding:* The SSE stream is functional and tested, but currently no frontend consumes it (Module 5 uses its own WebSocket on Port 8005).

### Health Aggregator (`health_aggregator.py`)
* Subscribes to `hev.v1.service.health`.
* Tracks heartbeats from each module. Implements a 30-second timeout; if a module heartbeats fail for >30s, its state is marked `STALE` and the cluster transitions to `DEGRADED`.

---

## 6. Deployment and Environment Readiness

### Port Allocation Matrix (Zero Collisions)
* `Port 4222 / 8222`: NATS JetStream Message Bus
* `Port 8000`: Module 6 API Gateway & SSE Stream
* `Port 8001`: Module 1 Trusted Ingestion & Replay Service
* `Port 8002`: Module 2 Unit AI & Tracking Service
* `Port 8003`: Module 3 Domain Fusion Service
* `Port 8004`: Module 4 Central AI & Human Approval Service
* `Port 8005`: Module 5 Shared Operational Picture Backend
* `Port 5173 / 80`: Module 5 React Operator Interface (Vite / Nginx)

### Dependency & Python Environment Analysis
* **Virtualenv:** Python 3.13.7 located at `E:\IBM project\.venv`.
* **Missing Pinned Requirements:**
  - Module 4 has no `requirements.txt` (relies purely on Python standard library).
  - Module 5 frontend dependencies are specified in `operator-frontend/package.json` but `node_modules` is not installed inside `operator-frontend/`.
* **Windows Compatibility:**
  - All file path resolution handles Windows backslashes and drive letters properly, except for Module 4's hardcoded test path.
  - Native NATS server runs via `nats-server.EXE`.

### Containerization Status
* `Module 5/docker-compose.yml`: Defines `backend` (FastAPI) and `frontend` (Nginx).
* `Module-6/docker-compose.yml`: Defines `nats-server` and `api-gateway`.
* *Missing Asset:* There is no root-level `docker-compose.yml` that orchestrates all six modules together.

### Onboarding & Reproduction Assessment
* **Current Limitation:** A new engineer cloning the repository cannot start the entire multi-tier system with a single script. Each module must currently be launched in a separate terminal window (`run_server.py` in Modules 1, 2, 3, `runner.py` in Module 4, `main.py` in Module 5, `run_gateway.py` in Module 6).

---

## 7. Security and Repository Hygiene Audit

### 1. Root `.gitignore` is Missing (Critical Security Vulnerability)
* **Finding:** There is **no `.gitignore` file in the repository root** `E:\IBM project`.
* **Risk:** The root `.env` file (which contains environment configurations) is untracked. Any recursive `git add .` command will inadvertently stage and commit `.env` into git history.

### 2. Committed Bytecode Files in Git (37 `.pyc` files)
* **Finding:** 37 compiled Python bytecode files (`.pyc`) are actively tracked in git:
  - 18 files under `Module 4/services/approval/__pycache__/` and `tests/__pycache__/`
  - 19 files under `Module 5/backend/app/__pycache__/` and `tests/__pycache__/`
* **Remediation Required:** Remove all `.pyc` files from git tracking (`git rm --cached`).

### 3. Hardcoded Localhost in Frontend Context
* **Finding:** `Module 5/operator-frontend/src/context/OperationalStateContext.tsx` hardcodes `http://127.0.0.1:8005` and `ws://127.0.0.1:8005`.
* **Risk:** In containerized deployments behind Nginx, browser requests attempt to connect to client-side localhost instead of the Nginx reverse proxy routes (`/api/` and `/ws/`).

### 4. Input Validation & RBAC Security
* **Module 4:** Strong security posture with constant-time Bearer token verification (`secrets.compare_digest`) and fine-grained RBAC roles (`Commander`, `Operator`, `Auditor`).
* **Module 6:** Strong cryptographic posture with HMAC-SHA256 release signing and Draft 2020-12 schema validation.

---

## 8. Critical Integration Blockers

1. **Test Runner Failure in Module 4:** 6 test errors in `test_service_health.py` prevent a clean 100% test pass on non-D: drives.
2. **Missing Frontend Build Distribution in Module 5:** Missing `operator-frontend/dist` directory causes `test_production_frontend_dist_bundle_integrity` to fail.
3. **NATS Subject Namespace Mismatch:** Module 3 uses `nexus.events.*` while Module 6 and Module 5 use `hev.v1.*`.
4. **Approval Loopback Disconnection:** Module 5 operator interface has approval decision dispatch hard-disabled, preventing closed-loop human-in-the-loop workflows.
5. **Missing Root `.gitignore`:** Exposes `.env` and local cache files to accidental git commits.

---

## 9. Exact Affected Files and Proposed Fixes

| File Path | Nature of Defect | Proposed Fix (Do Not Apply Yet) |
|---|---|---|
| `Module 4/services/approval/tests/test_service_health.py` | Hardcoded author path `D:/IBM/IBM-project/...` | Use `Path(__file__).resolve().parents[4] / "Module-3" / "contracts" / "service_health.schema.json"` |
| `Module-3/src/config.py` | Subject default mismatch (`nexus.*` vs `hev.v1.*`) | Update default values: `UNIT_EVENT_SUBJECT="hev.v1.unit.event"`, `DOMAIN_ALERT_SUBJECT="hev.v1.domain.alert"` |
| `Module 5/operator-frontend/src/context/OperationalStateContext.tsx` | Hardcoded `127.0.0.1:8005` URLs | Use relative URLs (`/api/v1/...`) and window.location-derived WebSocket URLs (`ws://${window.location.host}/ws/...`) |
| `Module 5/operator-frontend/src/components/Approval/ApprovalView.tsx` | Disabled approval submission button | Enable button and implement `POST /decisions` dispatch to Module 4 via backend proxy |
| `Module 5/operator-frontend/` | Missing production compilation | Execute `npm install && npm run build` to generate `dist/` bundle |
| `.gitignore` (Repository Root) | File does not exist | Create root `.gitignore` ignoring `.env`, `__pycache__/`, `*.pyc`, `.venv/`, `.vscode/` |
| `run_all_tests.py` | Only runs Modules 1, 2, and 3 | Add Module 4, Module 5 backend, and Module 6 test suites to the unified runner |

---

## 10. Prioritized Tasks (P0, P1, P2, P3)

### Priority P0 (Immediate Blockers & Hygiene)
* **P0.1: Create Root `.gitignore` & Remove Tracked `.pyc` Files:** Prevent `.env` exposure and purge 37 compiled bytecode files from git tracking.
* **P0.2: Fix Module 4 Test Path Resolution:** Update `test_service_health.py` to resolve schemas dynamically so all 204 tests pass.
* **P0.3: Compile Module 5 Operator Frontend:** Run `npm run build` in `operator-frontend` to produce `dist/` and fix the Stage 4 production test.

### Priority P1 (Contract & Subject Alignment)
* **P1.1: Harmonize NATS Topic Names:** Align Module 3 subject defaults with Module 6 topic registry (`hev.v1.*`).
* **P1.2: Fix Frontend API/WebSocket URLs:** Update `OperationalStateContext.tsx` to use environment-relative paths instead of hardcoded `127.0.0.1:8005`.
* **P1.3: Enable Human Approval Submission:** Connect `ApprovalView.tsx` in Module 5 to submit `ApprovalDecision` messages to Module 4 / NATS.

### Priority P2 (System Orchestration & Full-Stack Testing)
* **P2.1: Expand Unified Test Runner:** Update `run_all_tests.py` to execute all six modules in a single automated pass.
* **P2.2: Create Master Startup Script:** Provide a single command (`start_system.py`) to launch all services on their assigned ports.
* **P2.3: Build 6-Tier End-to-End Integration Verification:** Verify M1 (Frame) → M2 (Detect) → M3 (Fuse) → M4 (Recommend) → M5 (Approve) → M6 (Audit & Gateway).

### Priority P3 (Cleanup & Documentation)
* **P3.1: Archive Unused Root Angular Scaffold in Module 5:** Safely remove or isolate the unused Angular project to eliminate developer confusion.
* **P3.2: Create Unified Root `docker-compose.yml`:** Package the entire six-module system into a single multi-container deployment stack.
* **P3.3: Train VisDrone Model Weights:** Generate aerial detection weights `visdrone_yolov8n.pt`.

---

## 11. Specific Verification Criteria for Each Task

| Task ID | Task Description | Concrete Verification Criteria |
|---|---|---|
| **P0.1** | Root `.gitignore` and `.pyc` purge | `git status` shows no untracked `.env`; `git ls-files "*.pyc"` returns empty output. |
| **P0.2** | Fix Module 4 test path | `cd "Module 4" && pytest services/approval/tests -v` reports **204 passed, 0 errors, 0 failed**. |
| **P0.3** | Compile Module 5 frontend | `Test-Path "Module 5/operator-frontend/dist"` is True; `pytest tests/test_stage4_production.py` passes 100%. |
| **P1.1** | Align NATS subjects | Module 3 publishes `hev.v1.domain.alert`; verified received by Module 6 `MockSubscriber`. |
| **P1.2** | Relative frontend URLs | Operator interface successfully connects via Nginx reverse proxy without port 8005 in browser network log. |
| **P1.3** | Enable approval submission | Clicking `Approve` in Module 5 UI logs a new entry in Module 4's cryptographic audit ledger. |
| **P2.1** | Unified 6-module test runner | `python run_all_tests.py` executes all test suites and reports >760 passed tests. |
| **P2.2** | Master system launcher | `python start_system.py` starts all 6 services; health checks on ports 8000–8005 return HTTP 200. |
| **P2.3** | 6-tier E2E test | Synthetic camera frame produces a human-approved audit record in SQLite WAL ledger. |


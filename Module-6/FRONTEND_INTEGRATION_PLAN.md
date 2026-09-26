# Hierarchical AI System: Unified Monitoring Dashboard
## Frontend Inspection & Integration Architecture Plan (Prompt 20)

**Document ID:** `FRONTEND_INTEGRATION_PLAN.md`  
**Author:** Hierarchical AI System Integration Team  
**Date:** `2026-09-26`  
**Status:** Approved Architectural Blueprint  
**Target System:** Air-Gapped PS-1 Tabletop Research Prototype  

---

## 1. Executive Summary & Inspection Findings

### 1.1 Objective
This document presents the architectural inspection, gap analysis, and integration plan for a unified, read-only monitoring dashboard for the Hierarchical AI System. It evaluates whether an existing frontend can be extended or whether a dedicated dashboard service must be established.

### 1.2 Inspection Summary (Step 1 & Step 2 Findings)
A comprehensive inspection across the entire workspace repository revealed:

1. **Module 6 Status:**
   - Fully implemented, tested, and released under `RELEASE-M6-20260926-V1.0.0`.
   - All 9 frozen message contracts (`hev.v1.*`) are registered in `schemas/registry.json`.
   - `NatsBus` (`src/module6/nats_bus.py`) provides asynchronous publish/subscribe over NATS JetStream.
   - `HealthAggregator` (`src/module6/health_aggregator.py`) provides centralized health tracking and heartbeat staleness detection.
   - `Validator` (`src/module6/validator.py`) enforces strict Draft-07 JSON Schema validation.
   - `MockPublisher` / `MockSubscriber` simulate all 9 message types for autonomous multi-module integration testing.
2. **Module 5 Status (Frontend / API Check):**
   - **No Frontend Exists:** There is no existing dashboard, web interface, HTML/CSS/JS file, or client-side code anywhere in the workspace.
   - **No Module 5 Codebase Exists:** Module 5 is defined in the architecture specification and schema registry as the producer of `ApprovalDecision` (`hev.v1.approval.decision`) and `StateUpdate` (`hev.v1.state.update`), and as a consumer of `DomainAlert`, `Recommendation`, and `ServiceHealth`. However, its actual implementation and its planned "God's Eye View" / "Status View" have not yet been developed in this repository.
   - **No Web Backend Exists:** There is currently no Flask, FastAPI, or HTTP API running or installed in the workspace (only NATS internal port `8222` exposing raw broker daemon telemetry).
3. **Architectural Determination:**
   - Because **no frontend exists in Module 5 or anywhere else in the workspace**, there is no existing frontend to extend.
   - Creating a **dedicated, lightweight, read-only Unified Monitoring Dashboard** is necessary.
   - This dashboard will act as an independent passive observer on the NATS integration bus without mutating state or interfering with future Module 5 human-in-the-loop approval workflows.

---

## 2. Requirements & Data Availability Matrix (Step 3)

The dashboard provides single-pane-of-glass observability across the hierarchical pipeline. All displayed data must originate from actual message contracts and system components, with simulated feeds clearly distinguished from live components.

| # | Dashboard Domain | Target Data & Contract Subject | Source Component | Current Status (Real vs. Simulated) |
|---|---|---|---|---|
| **1** | **System Overview** | NATS connection state, message throughput, JetStream stream stats, active client counts. | NATS monitoring endpoint (`:8222/varz`, `:8222/jsz`) & `NatsBus`. | **REAL / LIVE**: Directly observable from the running local NATS broker. |
| **2** | **Module Health Matrix** | Runtime health states (`healthy`, `degraded`, `unhealthy`, `stale`) and heartbeat telemetry for Modules 1–6. | `HealthAggregator` subscribing to `hev.v1.service.health`. | **REAL ENGINE / MOCK DATA**: Aggregator engine and Module 6 self-health are REAL; heartbeats for Modules 1–5 are currently simulated via `MockPublisher`. |
| **3** | **Live Unit Events** | Real-time object detections, tracking IDs, bounding boxes, sensor coordinates (`hev.v1.unit.event`). | Module 2 (Detection/Tracking). | **SIMULATED**: Produced via `MockPublisher` or derived from `mot17_adapter.py` synthetic fixture. |
| **4** | **Domain Alerts** | Rule violations, geofence breaches, threat assessments (`hev.v1.domain.alert`). | Module 3 (Domain Reasoning). | **SIMULATED**: Produced via `MockPublisher`. |
| **5** | **Recommendations** | Suggested courses of action, priority levels, mitigation plans (`hev.v1.recommendation`). | Module 4 (Planning & Action). | **SIMULATED**: Produced via `MockPublisher`. |
| **6** | **Decisions & Status** | Operator approval/rejection decisions (`hev.v1.approval.decision`) and execution lifecycle status (`hev.v1.decision.status`). | Module 5 (Decisions) & Module 4 (Execution Status). | **SIMULATED**: Produced via `MockPublisher`. |
| **7** | **State Updates** | Tactical map mutations, entity positions, global operational state (`hev.v1.state.update`). | Module 5 Projector. | **SIMULATED**: Produced via `MockPublisher`. |
| **8** | **Bus Routing Topology** | Authorized producers, consumers, and subject mappings for all 9 message types. | `TopicRegistry` (`src/module6/registry.py`) and `schemas/registry.json`. | **REAL / AUTHORITATIVE**: Derived directly from the frozen schema registry. |
| **9** | **Audit & Validation Errors** | Schema validation failures, rejected envelopes, capture/replay logs. | `Validator` rejects, `HealthAggregator.errors`, and `JsonlCapture` logs. | **REAL / LIVE**: Actively captured and recorded in memory by the validation engine. |

---

## 3. Backend Architecture: Read-Only Monitoring Gateway (Step 4)

### 3.1 Core Principles & Security Invariants
1. **No Browser Direct Access to NATS:** The browser must **never** connect directly to the NATS broker (via raw TCP or WebSocket). Direct access would bypass schema enforcement, expose internal subject namespaces, and create severe security risks in air-gapped environments.
2. **Strictly Read-Only:** The backend gateway only consumes from NATS. It provides **zero** message publishing endpoints to the browser, eliminating the risk of unauthorized command injection.
3. **Localhost & Air-Gap Compliance:** The backend service binds strictly to `127.0.0.1` (e.g. `127.0.0.1:5000`). It requires **zero external cloud connectivity, zero third-party CDNs, and zero remote analytics**.
4. **Lightweight Python Web Server:** Implemented as a lightweight Python service (using Flask or Starlette/FastAPI) that integrates natively with the existing `module6` package.

### 3.2 Architectural Diagram

```
+-----------------------------------------------------------------------------------+
|                            NATS JETSTREAM BUS (127.0.0.1:4222)                    |
|  hev.v1.source.*  |  hev.v1.unit.event  |  hev.v1.domain.alert  |  hev.v1.service.health |
+-----------------------------------------------------------------------------------+
                                         │
                 Passive Async Consumer (NatsBus subscriber)
                                         ▼
+-----------------------------------------------------------------------------------+
|                  MODULE 6 MONITORING GATEWAY (127.0.0.1:5000)                     |
|                                                                                   |
|  +-----------------------+  +--------------------------+  +--------------------+  |
|  |   HealthAggregator    |  |  In-Memory Ring Buffers  |  |   TopicRegistry    |  |
|  | (Heartbeat & Stale)   |  | (Last 100 msgs / type)   |  | (Authoritative)    |  |
|  +-----------------------+  +--------------------------+  +--------------------+  |
|                                         │                                         |
|  +-----------------------------------------------------------------------------+  |
|  |                       HTTP REST & SSE SERVER (Flask)                        |  |
|  |  GET /api/overview       GET /api/health       GET /api/events              |  |
|  |  GET /api/registry       GET /api/audit        GET /api/stream (SSE)        |  |
|  +-----------------------------------------------------------------------------+  |
+-----------------------------------------------------------------------------------+
                                         │
                       HTTP / Server-Sent Events (SSE)
                                         ▼
+-----------------------------------------------------------------------------------+
|                     BROWSER FRONTEND (Single Page Application)                    |
|                                                                                   |
|  +------------------+  +-------------------+  +------------------+  +-----------+ |
|  | System Overview  |  | Module Health     |  | Live Event Feed  |  | Decision  | |
|  | & Bus Topology   |  | Matrix (1-6)      |  | (Filterable)     |  | Pipeline  | |
|  +------------------+  +-------------------+  +------------------+  +-----------+ |
+-----------------------------------------------------------------------------------+
```

### 3.3 Server-Sent Events (SSE) Real-Time Data Flow
- Rather than polling REST endpoints, the frontend opens a single persistent HTTP connection to `/api/stream` using the standard browser `EventSource` API.
- When the backend's internal `NatsBus` listener receives a new validated message on any `hev.v1.*` subject, it:
  1. Updates the in-memory ring buffer for that message type.
  2. Updates `HealthAggregator` if the message is a `ServiceHealth` heartbeat.
  3. Formats the envelope as a JSON event and yields it to all connected SSE clients:
     ```
     event: unit_event
     data: {"message_id": "...", "timestamp": "...", "payload": {...}}
     ```
- SSE is natively supported by all modern browsers, avoids WebSocket handshake overhead, automatically handles client reconnections, and adheres strictly to HTTP/1.1 unidirectional semantics.

---

## 4. Dashboard User Interface Design (Step 5)

The dashboard will be built using **modern Vanilla HTML5, CSS3, and ES6 JavaScript** (no Webpack, Vite, or Node.js runtime required). This guarantees zero build-step overhead, zero node_modules vulnerabilities, and 100% offline air-gap compatibility.

### 4.1 Visual Aesthetics & Design System
- **Color Palette:** Curated modern dark mode:
  - Background: Deep slate/black (`#0a0e17`, `#111827`)
  - Surface Cards: Subtle glassmorphism with border glow (`#1f2937`, border `#374151`)
  - Accent Colors: Vibrant status indicators (Emerald `#10b981` for Healthy, Amber `#f59e0b` for Degraded/Stale, Rose `#ef4444` for Error/Unhealthy, Cyan `#06b6d4` for Telemetry, Indigo `#6366f1` for Approvals)
- **Typography:** System font stack (`system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif`) with monospace accents for IDs and payloads (`'SF Mono', Consolas, 'Courier New'`).
- **Responsiveness:** Fluid grid layout adaptable to desktop operations center monitors (1080p, 1440p, 4K) as well as laptop displays.

### 4.2 Modular Dashboard Views

#### View 1: System Overview & Bus Topology
- **Metrics Bar:** Active NATS connection indicator (connected/disconnected, broker version, uptime), total messages ingested, message rate (msg/sec), active streams.
- **Topology Map:** Visual nodes representing Modules 1 through 6 with color-coded interconnection lines representing published and consumed subjects derived from `schemas/registry.json`.

#### View 2: Module Health Matrix (Modules 1–6)
- **6 Grid Cards (Modules 1 through 6):**
  - Current State Badge (`HEALTHY`, `DEGRADED`, `UNHEALTHY`, `STALE`, `UNKNOWN`).
  - Active Version (e.g. `1.0.0`).
  - Last Heartbeat Timestamp with live updating age counter (e.g., `4.2s ago`).
  - Staleness progress bar (turns amber when approaching the 30.0s threshold).
  - Diagnostic details drawer (subsystem checks, memory/CPU telemetry if reported).

#### View 3: Unified Live Message Stream
- **Interactive Event Feed:** Real-time chronological table or card feed of incoming messages.
- **Type Filter Badges:** One-click filtering by message type (`UnitEvent`, `DomainAlert`, `Recommendation`, `ApprovalDecision`, `DecisionStatus`, `StateUpdate`, `SourceHealth`, `ServiceHealth`).
- **Inspectable Payload Modal:** Clicking any message expands its full validated JSON envelope and payload with syntax highlighting and schema validation badge.

#### View 4: Operational Decision & Approval Pipeline
- Visual step-by-step pipeline tracker:
  1. `DomainAlert` (Module 3 detected an anomaly or breach)
  2. `Recommendation` (Module 4 proposed an action)
  3. `ApprovalDecision` (Module 5 human-in-the-loop decision: `APPROVED`, `REJECTED`, `MODIFIED`)
  4. `DecisionStatus` (Module 4 execution feedback: `IN_PROGRESS`, `COMPLETED`, `FAILED`)
  5. `StateUpdate` (Module 5 updated the tactical operational picture)

#### View 5: Audit & Validation Error Log
- Live log of invalid envelopes rejected by the schema validator.
- Diagnostic error messages (e.g., missing required fields, schema version mismatch, unknown properties).
- Active JSONL capture session status and record counts.

---

## 5. API Endpoint Specifications

All API responses are formatted as JSON (`application/json`) with standard UTC ISO-8601 timestamps.

### 5.1 REST Endpoints

#### `GET /api/overview`
Returns high-level system, broker, and aggregator telemetry.
```json
{
  "status": "online",
  "nats": {
    "connected": true,
    "url": "nats://127.0.0.1:4222",
    "server_version": "2.10.22",
    "jetstream_enabled": true
  },
  "metrics": {
    "total_messages_received": 1420,
    "messages_per_second": 12.4,
    "uptime_seconds": 3840.5
  },
  "modules_reporting": 6,
  "timestamp": "2026-09-26T10:30:00Z"
}
```

#### `GET /api/health`
Returns current health snapshot from `HealthAggregator.get_snapshot()` and `get_summary()`.
```json
{
  "summary": {
    "healthy": 5,
    "degraded": 1,
    "unhealthy": 0,
    "stale": 0,
    "unknown": 0,
    "total_services": 6
  },
  "services": {
    "module-1": {
      "service_id": "module-1",
      "state": "healthy",
      "reported_state": "healthy",
      "is_stale": false,
      "age_seconds": 3.2,
      "version": "1.0.0",
      "checked_at": "2026-09-26T10:29:56.8Z",
      "details": {"cameras_active": 4, "fps": 29.9}
    }
  }
}
```

#### `GET /api/messages?type=<MessageType>&limit=<N>`
Returns buffered recent messages from in-memory ring buffers.
- Query parameters:
  - `type` (optional): Filter by message type (e.g. `UnitEvent`, `DomainAlert`).
  - `limit` (optional, default `50`, max `200`): Maximum items to return.

#### `GET /api/registry`
Returns the authoritative topic registry derived from `schemas/registry.json`.
```json
{
  "version": "v1",
  "messages": [
    {
      "message_type": "UnitEvent",
      "subject": "hev.v1.unit.event",
      "producer": "Module 2",
      "consumers": ["Module 3", "Module 5", "Module 6"],
      "schema_file": "v1/unit_event.json"
    }
  ]
}
```

#### `GET /api/audit`
Returns recent validation errors, schema violations, and capture session stats.
```json
{
  "validation_errors": [
    {
      "timestamp": "2026-09-26T10:25:12Z",
      "message_id": "msg-err-01",
      "message_type": "UnitEvent",
      "error": "'confidence' must be <= 1.0"
    }
  ],
  "total_invalid_messages": 3
}
```

### 5.2 Server-Sent Events (SSE) Stream

#### `GET /api/stream`
- **Headers:** `Content-Type: text/event-stream`, `Cache-Control: no-cache`, `Connection: keep-alive`
- **Event Types:**
  - `event: health_update` - Yielded whenever a `ServiceHealth` message is processed or a service becomes stale.
  - `event: message` - Yielded for each incoming business event (`UnitEvent`, `DomainAlert`, etc.).
  - `event: validation_error` - Yielded when an invalid envelope is rejected.
  - `event: heartbeat` - Keep-alive comment sent every 15 seconds (`: ping`).

---

## 6. Reusable Components & File Inventory

### 6.1 Existing Reusable Assets (No Rewrite Required)
- **`src/module6/health_aggregator.py`**: Directly instantiated by the backend to handle health state tracking, heartbeat aging, and staleness detection.
- **`src/module6/nats_bus.py`**: Used by the backend gateway to subscribe to all 9 frozen subjects over NATS JetStream.
- **`src/module6/registry.py`**: Provides authoritative subject names, producer/consumer relationships, and schema resolution.
- **`src/module6/validator.py`**: Performs real-time schema validation on incoming messages before adding them to ring buffers.
- **`src/module6/mock_publisher.py`**: Reused for local testing and demonstration feeds without real hardware.
- **`schemas/registry.json`**: Provides contract definitions for the topology view.

### 6.2 Required New Files (For Subsequent Implementation)
When implementing the dashboard (in a future task), only the following isolated files are needed:

```
src/module6/dashboard/
├── __init__.py                # Package declaration
├── app.py                     # Lightweight Flask / ASGI backend & SSE streaming
├── state.py                   # In-memory ring buffer (last N events, thread-safe)
└── static/
    ├── index.html             # Single-page dashboard markup
    ├── css/
    │   └── dashboard.css      # Dark mode glassmorphic stylesheet
    └── js/
        ├── app.js             # Main controller & SSE connection manager
        ├── components/
        │   ├── overview.js    # System overview & NATS stats component
        │   ├── health.js      # Module 1–6 health matrix component
        │   ├── events.js      # Live message stream & filter component
        │   └── pipeline.js    # Decision & approval pipeline component
        └── utils.js           # Timestamp formatting, JSON syntax highlighter
```

Optional CLI launcher:
- `scripts/run_dashboard.py`: Convenient command to launch the dashboard server.

---

## 7. Dependencies, Packaging & Startup Commands

### 7.1 Dependency Plan
To maintain strict dependency pinning and air-gap integrity:
- **Option 1 (Flask):** `flask==3.1.0`, `werkzeug==3.1.3` (adds minimal lightweight dependencies to `requirements.txt`).
- **Option 2 (Python Standard Library `http.server`):** Zero external dependencies, though SSE requires custom thread management.
- **Recommendation:** Standard `flask` is recommended for robust SSE handling, static file serving, and clean REST routing.

### 7.2 Execution Workflow
```powershell
# 1. Ensure NATS is running (native or container):
python scripts/manage_native_nats.py start

# 2. Launch the Unified Monitoring Dashboard Backend:
python scripts/run_dashboard.py --port 5000

# 3. In a separate terminal, launch mock publisher to generate demo traffic:
python -m module6.mock_publisher --all --interval 1.5

# 4. Open in browser:
# http://127.0.0.1:5000
```

---

## 8. Verification & Testing Strategy

To ensure zero regressions across Module 6, the dashboard implementation must include:
1. **API Unit Tests (`tests/test_dashboard_api.py`):**
   - Verify `/api/overview`, `/api/health`, `/api/registry`, `/api/audit` endpoints return valid HTTP 200 and schema-compliant JSON.
   - Verify that all endpoints are read-only (`POST`, `PUT`, `DELETE` return HTTP 405 Method Not Allowed).
2. **SSE Streaming Tests (`tests/test_dashboard_sse.py`):**
   - Test event formatting and delivery over `/api/stream`.
   - Verify client disconnection cleanup.
3. **Ring Buffer Concurrency Tests:**
   - Verify thread safety of the message ring buffer under high ingestion rates (500+ msgs/sec).
4. **Air-Gap Verification:**
   - Confirm static files contain zero external CDN links (`https://fonts.googleapis.com`, `cdnjs.cloudflare.com`, etc.).
   - Verify server binds strictly to `127.0.0.1`.

---

## 9. Risks and Limitations

| Risk / Limitation | Description | Mitigation Strategy |
|---|---|---|
| **Memory Growth from Live Feeds** | Indefinite message caching could exhaust server memory. | Strict ring buffers (e.g. `collections.deque(maxlen=100)`) cap memory consumption to < 10 MB. |
| **Simulated Data Confusion** | Operators might confuse mock messages with real field data. | Persistent UI badge (`[SIMULATED FEED: MOCK PUBLISHER]`) displayed prominently on all synthetic feeds. |
| **High Event Ingestion Overhead** | Browser DOM lagging under high-frequency event streams (e.g. 30 FPS video frames). | The dashboard throttles browser DOM updates to a maximum of 10 renders/sec and filters raw video frames by default. |
| **Air-Gap CDN Failure** | External CSS/JS fonts failing in air-gapped environments. | 100% self-contained local static assets; zero external resource fetching. |

---

## 10. Conclusion & Strategic Recommendation

### Question: Should we extend Module 5's frontend or build a separate dashboard?

### Answer:
**We should build a separate, dedicated Unified Monitoring Dashboard within Module 6 (or as an independent monitoring gateway).**

**Rationale:**
1. **Module 5 Has No Existing Frontend:** Inspection confirmed that no frontend, UI, or web server exists in Module 5 or anywhere in the workspace. There is literally nothing to extend.
2. **Clear Separation of Concerns:**
   - **Module 5's Role:** Dedicated to human-in-the-loop operational decision-making (`ApprovalDecision`) and tactical map projection (`StateUpdate`). When built, it should focus on operator workflows.
   - **Unified Monitoring Dashboard's Role:** Dedicated to holistic system health, bus routing diagnostics, schema validation auditing, and multi-module pipeline telemetry.
3. **Passive Observer Safety:** Operating the monitoring dashboard as a read-only observer on Module 6 ensures that monitoring activity can never inadvertently alter operational state, publish rogue decisions, or interfere with frozen contract validation.

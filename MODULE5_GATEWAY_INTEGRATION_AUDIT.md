# Module 5 Dashboard and Module 6 Gateway Integration Audit

**System:** Air-Gapped Hierarchical AI System (PS-1 Architecture)  
**Author / Auditor:** Senior Software Architect & Technical Auditor  
**Audit Date:** November 2, 2026  
**Target:** `Module 5/operator-frontend/` & `Module-6/src/module6/gateway.py`  
**Status:** Authoritative Architectural & Technical Audit  

---

## 1. Verified Architecture and Request/Data Flow

### Current Reality vs. Architectural Target

```
                                CURRENT RUNTIME STATE
                                ═════════════════════

  [React Operator UI] (Port 5173)
       │
       │ (Hardcoded http://127.0.0.1:8005 & ws://127.0.0.1:8005)
       ▼
  [Module 5 Backend] (Port 8005)
       │
       ├──► Direct REST Poll: Module 2 (Port 8002 /health & data/observations.db)
       ├──► Direct REST Poll: Module 3 (Port 8003 /alerts)
       ├──► Direct REST Poll: Module 4 (Port 8004 /recommendations)
       └──► [LOCKED]: Outbound decision forwarding disabled
       
  [Module 6 Gateway] (Port 8000) ─── [DISCONNECTED FROM M5 FRONTEND]
       │
       └──► Subscribes to all 9 NATS JetStream topics (hev.v1.*)
       └──► Provides SSE stream (/api/events/stream)
       └──► Provides Decision Endpoint (POST /api/decisions)
```

```
                             TARGET INTEGRATED ARCHITECTURE
                             ══════════════════════════════

  [React Operator UI] (Port 5173 / Port 80 via Nginx Reverse Proxy)
       │
       ├──► Relative REST: /api/v1/state/snapshot & /api/v1/integrations/poll (Port 8005)
       ├──► Relative WebSocket: /ws/updates (Port 8005 State Delta Stream)
       └──► Relative REST: /api/decisions ──► Module 6 Gateway (Port 8000)
                                                    │
                                                    ▼
                                            NATS JetStream (4222)
                                            hev.v1.approval.decision
                                                    │
                                                    ▼
                                            Module 4 Approval Engine (8004)
                                            (14-point Validation Gate)
                                                    │
                                                    ▼
                                            NATS JetStream (4222)
                                            hev.v1.decision.status
                                                    │
                                      ┌─────────────┴─────────────┐
                                      ▼                           ▼
                           Module 5 Backend (8005)       Module 6 Gateway (8000)
                           (State Projector Updates)     (Broadcasts to SSE Clients)
```

---

## 2. Phase 1 — Frontend Build Audit

### 2.1 File & Package Structure
- **Location:** `Module 5/operator-frontend/`
- **Application Framework:** React 18.3.1 (`react`, `react-dom`)
- **Language & Build Tool:** TypeScript 5.6.3, Vite 5.4.11 (`@vitejs/plugin-react` 4.3.3)
- **Geospatial & Visual Libraries:** CesiumJS 1.120.0 (`cesium`, `vite-plugin-cesium` 1.2.22), Lucide React 0.460.0
- **Package Manifests:** Both `package.json` (560 B) and `package-lock.json` (85.7 KB) are present.

### 2.2 Why `node_modules/` and `dist/` Are Missing
1. **Git Policy:** `Module 5/operator-frontend/.gitignore` contains:
   ```gitignore
   node_modules/
   dist/
   dist-ssr/
   *.local
   .vscode/
   ```
   Both directories are intentionally ignored from Git tracking to avoid committing massive binaries.
2. **Local Execution Status:** `npm install` (or `npm ci`) has not yet been executed locally in `operator-frontend/`.
3. **Consequence:** `Module 5/backend/tests/test_stage4_production.py` fails at line 87 (`assert dist_dir.exists(), "operator-frontend/dist must exist"`) because the production bundle has not been generated.

### 2.3 Build Execution & Environment Requirements
1. **Node.js & NPM Availability:**
   - Host environment has Node.js `v22.19.0` and NPM `10.9.3` installed.
   - **Windows ExecutionPolicy Issue:** Running `npm` in PowerShell directly fails with `PSSecurityException` because `npm.ps1` execution is disabled on the host machine.
   - **Verified Workaround:** Running via `cmd /c npm <args>` or `npm.cmd <args>` bypasses the PowerShell execution policy restriction completely and executes normally.
2. **Offline / Air-Gapped Network Connectivity:**
   - Direct NPM network ping (`npm ping`) does not complete due to air-gapped/firewalled environment boundaries.
   - Local NPM cache (`C:\Users\abhin\AppData\Local\npm-cache`) contains **26,852 cached package files**.
   - Running `cmd /c npm ci --prefer-offline` or `cmd /c npm install --offline` can leverage local cache if dependencies match; otherwise, an internet connection or an offline tarball/proxy is required.
3. **Build Script:**
   - `npm run build` runs `tsc && vite build`.
   - Requires Cesium assets to be copied into `dist/cesium/` by `vite-plugin-cesium`.

---

## 3. Phase 2 — API Integration & Request Routing

### 3.1 Trace of Frontend Requests (`OperationalStateContext.tsx`)

| Request Target | Client Code Location | Method | Endpoint URL | Purpose | Handling & Headers |
|---|---|---|---|---|---|
| **State Snapshot** | `OperationalStateContext.tsx:92` | `GET` | `http://127.0.0.1:8005/api/v1/state/snapshot` | Hydrates entities, alerts, and recommendations | No auth headers; sets status to `SYNCHRONIZED` on HTTP 200. |
| **Integrations Poll** | `OperationalStateContext.tsx:118` | `POST` | `http://127.0.0.1:8005/api/v1/integrations/poll` | Triggers backend to query peer modules (M2, M3, M4) | No auth headers; triggers `resyncSnapshot()` upon success. |
| **Ordered Delta Stream** | `OperationalStateContext.tsx:140` | `WebSocket` | `ws://127.0.0.1:8005/ws/updates?client_version={v}` | Real-time ordered state delta stream | Reconnect timeout: 3000ms. Verifies `delta.from_version === current_version`. Emits `{type: "ACK", version: v}`. |

### 3.2 Backend Routing & Upstream Data Ingestion (`upstream_collector.py`)

Module 5 backend polls peer modules directly rather than listening to NATS JetStream:
- **Module 2 Polling (`collect_module2`):** Queries `http://127.0.0.1:8002/health` and reads `Module 2/data/observations.db`.
- **Module 3 Polling (`collect_module3`):** Queries `http://127.0.0.1:8003/alerts`.
- **Module 4 Polling (`collect_module4`):** Queries `http://127.0.0.1:8004/recommendations`.
- **Live vs. Mock Behavior:**
  - If peer HTTP services are online, ingestion is **100% LIVE**.
  - If peer HTTP services are offline/unreachable, `UpstreamCollector` gracefully falls back to deterministic local fixtures (e.g. `REC-OSM-SZ-001` for Module 4, `bangalore_sensitive_zones.geojson` for Module 3).

### 3.3 Reverse Proxy Disconnect (`nginx.conf`)
- In `Module 5/operator-frontend/nginx.conf`:
  - `location /api/` proxies to `http://backend:8005/api/`
  - `location /ws/` proxies to `http://backend:8005/ws/`
- **The Defect:** In `OperationalStateContext.tsx`, URLs hardcode `http://127.0.0.1:8005` and `ws://127.0.0.1:8005`. When accessed via Nginx on port 80 or 5173, browser requests bypass Nginx and attempt direct loopback connections to the client's own machine.

---

## 4. Phase 3 — Human Approval Workflow Audit

### 4.1 Button Status & Invariant Enclosure
In [`ApprovalView.tsx`](file:///e:/IBM%20project/Module%205/operator-frontend/src/components/Approval/ApprovalView.tsx#L94-L109):
- **Approve Button (Lines 94–101):**
  ```tsx
  <button
    disabled
    className="btn-approve-locked"
    title="Decision submission is locked in Stage 2 (Read-Only Mode)"
  >
    <CheckCircle size={14} />
    <span>Approve (Locked)</span>
  </button>
  ```
- **Reject Button (Lines 102–109):**
  ```tsx
  <button
    disabled
    className="btn-reject-locked"
    title="Decision submission is locked in Stage 2 (Read-Only Mode)"
  >
    <XCircle size={14} />
    <span>Reject (Locked)</span>
  </button>
  ```
- **Finding:** Both buttons have hardcoded `disabled` attributes.
- **Finding:** Neither button has an `onClick` handler assigned.
- **Root Cause:** The developer locked decision submission during Stage 2 under the strict non-execution invariant, deferring outbound dispatch until integration phase.

### 4.2 Approval Contract Compatibility
* **Module 4 Expected Contract (`ApprovalDecision`):**
  ```json
  {
    "decision_id": "DEC-uuid",
    "recommendation_id": "REC-uuid",
    "evidence_hash": "sha256:...",
    "operator_id": "operator-id",
    "role": "AUTHORIZED_OPERATOR",
    "decision": "APPROVED",
    "reason": "Text explanation",
    "signed_at": "ISO-8601-UTC"
  }
  ```
* **Frontend State Available in `ApprovalView.tsx`:**
  - `rec.recommendation_id`: Available (`rec.recommendation_id`).
  - `rec.evidence_hash`: Available (`rec.evidence_hash`).
  - `operator_id`: Available in `StatusHeader.tsx` (default `operator-duty-01`).
  - `role`: Available (e.g. `AUTHORIZED_OPERATOR`, `COMMAND_DIRECTOR`).
* **Conclusion:** The frontend possesses all required metadata to construct a 100% schema-compliant `ApprovalDecision` payload.

### 4.3 Missing Outbound Endpoint in Module 5 Backend
* `Module 5/backend/app/api/` has **zero endpoints for accepting or forwarding operator approvals**.
* In `Module 5/backend/app/integrations/upstream_collector.py` line 13:
  `# Approval forwarding and execution remains strictly LOCKED.`
* To enable approval submissions, either:
  1. Module 5 Backend must add `POST /api/v1/decisions` proxying to Module 4 port 8004 / NATS, OR
  2. The frontend must dispatch directly to Module 6 Gateway `POST http://127.0.0.1:8000/api/decisions`.

---

## 5. Phase 4 — Module 6 API Gateway Integration Audit

### 5.1 Gateway Capabilities (`gateway.py`)
1. **NATS JetStream Ingestion:** Gateway connects to NATS JetStream and subscribes to all 9 frozen subjects:
   - `hev.v1.source.frame`
   - `hev.v1.source.health`
   - `hev.v1.unit.event`
   - `hev.v1.domain.alert`
   - `hev.v1.recommendation`
   - `hev.v1.approval.decision`
   - `hev.v1.decision.status`
   - `hev.v1.state.update`
   - `hev.v1.service.health`
2. **Server-Sent Events (SSE) Stream (`/api/events/stream`):**
   - Automatically multiplexes and streams contract-validated messages to connected browsers.
   - Emits named events: `event: connect`, `event: ping`, `event: Recommendation`, `event: DecisionStatus`, `event: StateUpdate`.
   - Bounded queues drop oldest events if consumers are slow, preventing server memory bloat.
3. **Built-in Operator Decision Submission (`POST /api/decisions`):**
   - Implements authentication via `X-Operator-Id` and `X-Role` headers.
   - Enforces RBAC (`commander`, `supervisor`, `operator`, `admin`).
   - Validates `ApprovalDecision` payload against Draft 2020-12 JSON schema.
   - Publishes valid envelope directly to NATS `hev.v1.approval.decision`.
   - Returns HTTP 200 with tracking event ID.
4. **CORS Configuration:**
   - In `gateway.py` lines 422–428: `allow_origins=["*"]`, `allow_credentials=True`, `allow_methods=["GET", "POST", "OPTIONS"]`.
   - Permissive and ready for cross-origin browser requests from port 5173 or 80.

### 5.2 The Port 8000 vs. Port 8005 Dual-Architecture Matrix

| Dimension | Module 5 Backend (Port 8005) | Module 6 Gateway (Port 8000) |
|---|---|---|
| **Primary Role** | In-memory Tactical State Projector & SOP | Integration Bus, SSE Stream & NATS Broker Bridge |
| **Real-time Protocol** | WebSockets (`/ws/updates`) with ACK/Delta versioning | Server-Sent Events (`/api/events/stream`) |
| **NATS Connectivity** | Currently INACTIVE (disabled in config) | ACTIVE (connected to JetStream `HEV_EVENTS`) |
| **Decision Handling** | None (Locked read-only) | Full RBAC `POST /api/decisions` $\rightarrow$ NATS |
| **Frontend Current Coupling** | High (All frontend fetches point to 8005) | Zero (Frontend currently unaware of port 8000) |

---

## 6. Exact Files and Line References

| File | Lines | Issue / Observation |
|---|---|---|
| `Module 5/operator-frontend/src/context/OperationalStateContext.tsx` | 92, 118, 140 | Hardcoded `http://127.0.0.1:8005` and `ws://127.0.0.1:8005`. |
| `Module 5/operator-frontend/src/components/Approval/ApprovalView.tsx` | 94–109 | `disabled` attribute on `Approve` and `Reject` buttons; no `onClick` handlers. |
| `Module 5/operator-frontend/src/components/Approval/ApprovalView.tsx` | 23–26 | Locked gate banner indicating read-only stage. |
| `Module 5/operator-frontend/nginx.conf` | 28–48 | Configured reverse proxy for `/api/` and `/ws/` to backend:8005. |
| `Module 5/backend/app/integrations/upstream_collector.py` | 13, 502–560 | Module 4 polling implemented; decision outbound locked. |
| `Module 5/backend/app/main.py` | 69–72 | No decision submission route registered. |
| `Module 5/backend/tests/test_stage4_production.py` | 87 | Assertion failing due to missing `operator-frontend/dist`. |
| `Module-6/src/module6/gateway.py` | 422–428 | Open CORS configured (`allow_origins=["*"]`). |
| `Module-6/src/module6/gateway.py` | 713–790 | Fully functional `POST /api/decisions` endpoint publishing to NATS. |
| `Module-6/src/module6/gateway.py` | 813–867 | Fully functional SSE stream `/api/events/stream`. |

---

## 7. Prioritized Fixes and Action Plan

### Priority 1: Compile Operator Frontend Bundle (Fixes Test & Deployment)
* **Action:** Run `cmd /c npm ci && cmd /c npm run build` inside `Module 5/operator-frontend`.
* **Responsible Owner:** Module 5 Owner (Assisted by Module 6 Lead).
* **Expected Result:** `operator-frontend/dist` created; `pytest test_stage4_production.py` passes 100%.

### Priority 2: Use Relative Paths in `OperationalStateContext.tsx`
* **Action:** Replace hardcoded `127.0.0.1:8005` with:
  - Snapshot: `/api/v1/state/snapshot`
  - Poll: `/api/v1/integrations/poll`
  - WebSocket: `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws/updates?client_version=${versionRef.current}`
* **Responsible Owner:** Module 5 Owner.
* **Expected Result:** UI works seamlessly in Vite dev server (via proxy) and Nginx production container.

### Priority 3: Wire Approval Decisions from Frontend to Gateway / Module 4
* **Action:**
  1. Unlock `Approve` and `Reject` buttons in `ApprovalView.tsx`.
  2. Implement `handleDecision(decision: 'APPROVED' | 'REJECTED')`:
     - Construct `ApprovalDecision` payload with active `recommendation_id`, `evidence_hash`, `operator_id`, and `role`.
     - Dispatch `POST` to Module 6 Gateway `http://127.0.0.1:8000/api/decisions` (or via Module 5 backend proxy `POST /api/v1/decisions` $\rightarrow$ Module 4 port 8004).
* **Responsible Owner:** Module 5 Owner & Module 6 Lead.
* **Expected Result:** Clicking "Approve" dispatches decision to NATS/Module 4, transitions status, and records an entry in the SQLite WAL audit ledger.

---

## 8. Test Plan for Approval & Real-Time Dashboard Updates

### Test Case 1: Frontend Asset Compilation & Integrity
* **Command:** `cd "Module 5/operator-frontend" && cmd /c npm run build`
* **Verification:** `dist/index.html` and `dist/assets/*.js` exist; `pytest Module 5/backend/tests/test_stage4_production.py` passes.

### Test Case 2: Live Ingestion & WebSocket Delta Distribution
1. Start Module 5 Backend: `python -m uvicorn app.main:app --port 8005`.
2. Connect WebSocket client to `ws://127.0.0.1:8005/ws/updates?client_version=0`.
3. Trigger upstream poll: `curl -X POST http://127.0.0.1:8005/api/v1/integrations/poll`.
4. **Verification:** WebSocket client receives `ORDERED_DELTA` message with `entity_type="recommendation"`, incrementing stream version.

### Test Case 3: Live Approval Submission & Audit Trail Recording
1. Start Module 4 Approval Service: `python "Module 4/run_server.py" --port 8004`.
2. Start Module 6 API Gateway: `python "Module-6/scripts/run_gateway.py" --port 8000`.
3. Submit decision via Gateway:
   ```powershell
   curl.exe -X POST http://127.0.0.1:8000/api/decisions `
     -H "Content-Type: application/json" `
     -H "X-Operator-Id: operator-lead-01" `
     -H "X-Role: supervisor" `
     -d '{"recommendation_id":"REC-OSM-SZ-001","evidence_hash":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","decision":"APPROVED","rationale":"Authorized for operational review"}'
   ```
4. **Verification:**
   - Gateway returns HTTP 200 with `decision_id`.
   - NATS publishes message to `hev.v1.approval.decision`.
   - Gateway SSE stream emits `event: DecisionStatus`.
   - Module 4 SQLite WAL ledger verifies tamper-evident integrity via `GET http://127.0.0.1:8004/cop`.


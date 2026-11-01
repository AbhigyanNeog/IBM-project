# Module 5: Stage 4 Production Deployment & Packaging Guide

**System:** IBM Hierarchical Autonomous System  
**Module:** Module 5 – Shared Operational Picture, 3D God's Eye View & Operator Interface  
**Version:** 1.0.0-production (Air-Gapped Compliance Profile)  
**Security Classification:** High-Assurance Air-Gapped / Human-in-the-Loop Locked  

---

## 1. Executive Summary & Production Topology

Stage 4 completes the production deployment, packaging, and high-assurance verification of Module 5. It provides containerized and native execution configurations designed to run with **zero external internet dependency** in strict compliance with the **PS-1 Air-Gapped Hierarchical AI System** specification.

```
+-----------------------------------------------------------------------------------+
|                        MODULE 5 PRODUCTION ARCHITECTURE                           |
+-----------------------------------------------------------------------------------+
|                                                                                   |
|   +--------------------------+                   +----------------------------+   |
|   |   Operator Frontend      |                   |   FastAPI Backend Server   |   |
|   |   (React 18 + Vite 5 +   |  HTTP/REST (8005) |   (Python 3.11 / Uvicorn)  |   |
|   |    CesiumJS 3D HUD)      |------------------>|   State Projector (v23)    |   |
|   |   Port: 5173 (or 80)     |<------------------|   WebSocket (/ws/updates)  |   |
|   +--------------------------+    WebSocket      +----------------------------+   |
|                |                                                |                 |
|   Air-Gapped Natural Earth TMS                     Multi-Module Ingress Collector |
|   (/cesium/tiles/ne2_tms)                                       |                 |
|                                         +-----------------------+-----------------+
|                                         |            |              |             |
|                                         v            v              v             v
|                                      Module 1     Module 2       Module 3      Module 4
|                                      Sensors       Vision         Domain       Central AI
|                                      Registry     YOLOv8 BBox   Threat Alert   Read-Only
|                                      (16 items)    (4 items)     (1 item)      (1 item)
+-----------------------------------------------------------------------------------+
```

---

## 2. Key Production Architectural Invariants

1. **Air-Gapped by Default (`OPERATIONAL_MODE=offline`)**:
   - Zero internet calls to Cesium Ion, external basemaps, CDNs, or external tracking services.
   - 3D Terrain and imagery are served exclusively from local Natural Earth II TMS tiles (`public/cesium/tiles/ne2_tms/`).
2. **Monotonic Stream Versioning & Resynchronization**:
   - Every ingested delta increments integer `stream_version`.
   - WebSockets automatically commands `SNAPSHOT_REQUIRED` on detected version gaps.
3. **Locked Human Approval Gate**:
   - Module 4 recommendations (`REC-OSM-SZ-001`) remain strictly **read-only**.
   - Decision submission endpoints (`/api/v1/decisions`) return `HTTP 404`.
   - UI decision buttons carry the `disabled` HTML attribute.
4. **Coordinate Integrity & Anti-Fabrication**:
   - Logical sensors without GPS remain strictly unplotted (`coordinates: null`).
   - YOLOv8 image bounding boxes (`[0..1]`) are never projected as fake GPS coordinates.
   - Bangalore threat zone pin strictly utilizes authoritative WGS84 GPS (`12.973397, 77.596443`).

---

## 3. Production Deployment Options

Module 5 provides two production deployment modalities:
1. **Option A: Containerized Deployment (Docker Compose)**
2. **Option B: Native Air-Gapped Deployment (Zero Docker Dependency)**

---

### Option A: Containerized Production (`docker-compose.yml`)

Designed for environments with Docker and Docker Compose installed.

#### 1. Configuration & Topology
The compose topology is defined in `Module 5/docker-compose.yml`:
- **`backend`**: Built from `backend/Dockerfile` (Python 3.11-slim, non-root user `module5`, port `8005:8005`).
- **`frontend`**: Built from `operator-frontend/Dockerfile` (Multi-stage Node 20 builder + Nginx 1.27-alpine, port `5173:80`).
- **`networks`**: Dedicated bridge network `module5-net`.
- **`volumes`**: Read-only volume mounts (`:ro`) to peer module directories for deterministic replay.

#### 2. Startup Command
```bash
cd "Module 5"
docker compose up -d --build
```

#### 3. Verification & Health Probes
```bash
docker compose ps
docker compose logs -f backend
```
Both containers incorporate built-in `HEALTHCHECK` directives:
- Backend: `curl -f http://127.0.0.1:8005/api/v1/health`
- Frontend: `wget -q --spider http://127.0.0.1:80/`

---

### Option B: Native Air-Gapped Production (Zero Docker Dependency)

Designed for developer workstations, air-gapped field laptops, or appliances without container virtualization.

#### 1. Windows Execution (PowerShell)
```powershell
cd "Module 5"
.\scripts\start_production.ps1
```
The startup script automatically:
1. Validates Python 3.11+ and Node.js runtimes.
2. Compiles the frontend production bundle (`operator-frontend/dist`) if not already built.
3. Spawns the Uvicorn FastAPI backend on port 8005.
4. Triggers the upstream ingress collector (`POST /api/v1/integrations/poll`) to populate state snapshot to `v23`.
5. Launches the production frontend server on port 5173.

To stop services:
```powershell
.\scripts\stop_production.ps1
```

#### 2. Linux / macOS Execution (POSIX Bash)
```bash
cd "Module 5"
chmod +x ./scripts/start_production.sh ./scripts/stop_production.sh
./scripts/start_production.sh
```
To stop services:
```bash
./scripts/stop_production.sh
```

---

## 4. Production Verification & Test Suite

Module 5 includes an automated production verification suite with **41 backend unit, integration, and deployment tests** plus a standalone operational verifier script.

### 1. Standalone Production Verifier
Run the standalone verifier against live running services:
```powershell
python scripts/verify_production.py
```
**Verification Output:**
```text
======================================================================
  STAGE 4: MODULE 5 PRODUCTION DEPLOYMENT VERIFICATION
======================================================================

CHECK                                  RESULT     DETAILS                       
--------------------------------------------------------------------------------
 [PASS]  Backend Health Probe                 PASS       34.4ms, status=HEALTHY        
 [PASS]  Authoritative Snapshot               PASS       Entities=21, Alerts=1, Recs=1, Version=v23
 [PASS]  Frontend Production Root             PASS       6.3ms, size=742B              
 [PASS]  Cesium 3D Engine Bundle              PASS       3.0ms, size=15.11MB           
 [PASS]  Air-Gapped Natural Earth Tiles       PASS       5.3ms, TMS tilemapresource.xml verified
 [PASS]  Security: Decision Endpoint Blocked  PASS       Status: 404 (Must be 404/405) 
 [PASS]  Security: NATS Port 4222 Inactive    PASS       Listening: False (Must be False)
 [PASS]  Governance: Human Gate Locked        PASS       Gate Status: LOCKED (Stage 1 Read-Only)
================================================================================
STAGE 4 PRODUCTION VERIFICATION: ALL CHECKS PASSED (100% OPERATIONAL)
```

### 2. Full Test Suite Execution (41 / 41 Tests Passed)
```powershell
cd "Module 5/backend"
python -m pytest tests -v
```
- **REST & Snapshot Tests**: 2 tests passed.
- **Connection Manager & Delta Sync**: 3 tests passed.
- **Freshness Tracker**: 2 tests passed.
- **Stage 3 End-to-End Integration**: 7 tests passed.
- **Stage 3 Failure & Recovery**: 10 tests passed.
- **Stage 4 Production Deployment**: 7 tests passed.
- **State Projector & History**: 3 tests passed.
- **Upstream Ingress & REST**: 7 tests passed.
- **Total:** **41 / 41 PASSED (100% Pass Rate)**

---

## 5. Integration with Module 6 Assurance Spine

Module 5 aligns with the frozen Version 1 message contracts defined by Module 6:
- **Port Allocations**:
  - Module 5 Backend: `8005`
  - Module 5 Frontend: `5173` (or `80` in container network)
- **Service Health Contract (`schemas/v1/service_health.json`)**:
  - `GET /api/v1/health` emits health payloads conforming to Module 6 aggregator standards (`service_name`, `status`, `operational_mode`, `stream_version`, `timestamp`).
- **NATS Bus Readiness**:
  - NATS port 4222 and approval publication remain inactive during Stage 4 until the Module 6 cryptographic signing contract is formally authorized.

---

## 6. Maintenance & Operational Runbook

| Operation | Command / Procedure |
| :--- | :--- |
| **Inspect Running Health** | `curl http://127.0.0.1:8005/api/v1/health` |
| **Inspect State Snapshot** | `curl http://127.0.0.1:8005/api/v1/state/snapshot` |
| **Force Ingress Poll** | `curl -X POST http://127.0.0.1:8005/api/v1/integrations/poll` |
| **Rebuild Frontend Bundle** | `cd operator-frontend && npm run build` |
| **Run Production Verification**| `python scripts/verify_production.py` |
| **Run Regression Test Suite** | `cd backend && python -m pytest tests -v` |


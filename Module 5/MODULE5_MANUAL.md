# Module 5: Shared Operational Picture & Operator Interface
## Developer Execution Guide (Phase 1 Baseline)

This document provides exact instructions to run and test the Module 5 **FastAPI Backend** and **React + Vite + CesiumJS Frontend** independently, while preserving the existing Angular project unmodified.

---

## 1. Directory Structure Overview

```
Module 5/
├── backend/                       # FastAPI State Projection Service (Port 8005)
│   ├── app/
│   │   ├── main.py                # REST & WebSocket (/ws/updates) server
│   │   ├── config.py              # Configuration & configurable freshness thresholds
│   │   ├── models/                # Internal canonical state models
│   │   ├── adapters/              # Pluggable external message adapter interface
│   │   ├── projector/             # State projector (monotonic stream_version)
│   │   ├── freshness/             # Staleness evaluation engine
│   │   ├── ws/                    # WebSocket connection manager with gap detection
│   │   └── api/                   # Snapshot and health endpoints
│   ├── tests/                     # Deterministic unit test suite
│   └── requirements.txt
│
├── operator-frontend/             # React + Vite + TypeScript Operator Interface (Port 5173)
│   ├── src/
│   │   ├── components/            # God's Eye View (CesiumJS), List, Timeline, Drawer, Approval
│   │   ├── context/               # WebSocket synchronization & snapshot catch-up
│   │   ├── config/                # Strict offline (air-gapped) vs cloud map profiles
│   │   └── types/                 # TypeScript interfaces mirroring internal state
│   ├── package.json
│   └── vite.config.ts
│
├── docs/
│   └── INTEGRATION_REQUIREMENTS.md # Pending contract verification register for Students 1-4 & 6
│
└── [Existing Angular 21 Files]    # 100% UNTOUCHED (package.json, angular.json, src/, etc.)
```

---

## 2. Running the FastAPI Backend

### Prerequisites
* Python 3.11+
* Installed packages from `backend/requirements.txt`:
  ```bash
  python -m pip install -r backend/requirements.txt
  ```

### Starting the Backend
From the `Module 5` root:
```powershell
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8005 --reload
```

### Verifying Backend Endpoints
* **Service Health:** `GET http://127.0.0.1:8005/api/v1/health`
* **State Snapshot:** `GET http://127.0.0.1:8005/api/v1/state/snapshot`
* **Real-Time WebSocket:** `ws://127.0.0.1:8005/ws/updates?client_version=0`

### Running Backend Unit Tests
```powershell
cd backend
python -m pytest tests -v
```

---

## 3. Running the React + Vite Operator Frontend

### Prerequisites
* Node.js v18+ & npm

### Starting the Frontend
From the `Module 5` root:
```powershell
cd operator-frontend
npm run dev
```
Open your browser to: `http://localhost:5173`

---

## 4. Key Architectural Guarantees

1. **Air-Gapped by Default:**
   * The offline profile runs with zero internet dependency. Cesium Ion, external imagery servers, geocoding, and telemetry calls are disabled.
2. **Server-Maintained Versioning & Gap Detection:**
   * Every state delta advances a strictly monotonic integer `stream_version`.
   * Clients submit their acknowledged version. If a client falls behind or drops a delta, the server detects the version gap and commands an automatic snapshot refresh.
3. **Preserved Peer Contracts:**
   * No invented dummy entities, mock modules, or fake schemas. All external subjects are documented in `docs/INTEGRATION_REQUIREMENTS.md` awaiting peer verification.
4. **Human-in-the-Loop Approval Safeguards:**
   * Approval actions remain locked in Phase 1 until Student 4's cryptographic signing contract and authorization schema are finalized.


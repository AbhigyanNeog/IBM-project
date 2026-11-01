# NEXORA: Module 1, 2, and 3 Setup & Execution Guide

**Project:** NEXORA — Dual-Compliant Hierarchical AI Research Prototype  
**Scope:** Developer guide for team members working on Module 1, Module 2, or Module 3.  

---

## 1. Quickstart (One-Command Commands)

| Objective | Exact Command | Description |
| :--- | :--- | :--- |
| **Run Complete Pipeline** | `python run_pipeline.py` | Executes M1 Ingestion $\rightarrow$ M2 YOLOv8 Inference $\rightarrow$ M3 Domain Fusion |
| **Run All 71 Tests** | `python run_all_tests.py` | Executes test suites for Module 1, Module 2, and Module 3 |
| **Start Module 1 Service** | `cd "Module 1" && python run_server.py --port 8001` | Starts Ingestion API & Web Camera UI on port 8001 |
| **Start Module 2 Service** | `cd "Module 2" && python run_server.py --port 8002` | Starts Unit AI Edge Inference API on port 8002 |
| **Start Module 3 Service** | `cd "Module-3" && python run_server.py --port 8003` | Starts Domain Fusion API & NATS listener on port 8003 |

---

## 2. Environment Setup & Dependencies

NEXORA uses a shared Python 3.11/3.12/3.13 virtual environment.

### 2.1 Activate Virtual Environment
```powershell
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1

# Linux / macOS:
source .venv/bin/activate
```

### 2.2 Install Module Dependencies
Each module provides an independent `requirements.txt`:
```powershell
# Install all 3 module requirements:
pip install -r "Module 1/requirements.txt"
pip install -r "Module 2/requirements.txt"
pip install -r "Module-3/requirements.txt"
```

---

## 3. Configuration & Ports Matrix

To avoid port collisions when developing on a single laptop, the modules use dedicated ports:

| Module | Service Name | Default Port | Health Endpoint | Docs URL |
| :--- | :--- | :---: | :--- | :--- |
| **Module 1** | Ingestion & Camera Gateway | `8001` | `http://127.0.0.1:8001/health` | `http://127.0.0.1:8001/docs` |
| **Module 2** | Unit AI & Edge Inference | `8002` | `http://127.0.0.1:8002/health` | `http://127.0.0.1:8002/docs` |
| **Module 3** | Domain Fusion & Threat Service | `8003` | `http://127.0.0.1:8003/health` | `http://127.0.0.1:8003/docs` |
| **Module 6** | API Gateway (if running) | `8000` | `http://127.0.0.1:8000/health` | `http://127.0.0.1:8000/docs` |

### Environment Variables (Optional Overrides)
```powershell
# Module 1
$env:MODULE1_HOST = "127.0.0.1"
$env:MODULE1_PORT = "8001"

# Module 2
$env:MODULE2_HOST = "127.0.0.1"
$env:MODULE2_PORT = "8002"

# Module 3
$env:MODULE3_HOST = "0.0.0.0"
$env:MODULE3_PORT = "8003"
$env:NATS_URL = "nats://127.0.0.1:4222"
```

---

## 4. Module-by-Module Developer Workflows

### 4.1 Module 1: Data Acquisition & Trusted Ingestion

```powershell
cd "Module 1"

# 1. Start Ingestion API and Camera Capture Web Page
python run_server.py --port 8001

# 2. Open browser for camera capture:
# Navigate to http://127.0.0.1:8001/
# Click "Start Camera" to capture and ingest live frames at 1-5 FPS.

# 3. Check Dataset Inventory via CLI:
python cli.py inventory

# 4. Run Module 1 automated tests:
pytest -v
```

### 4.2 Module 2: Unit AI & Edge Tracking

```powershell
cd "Module 2"

# 1. Start Edge Inference FastAPI Service
python run_server.py --port 8002

# 2. Run Replay Stream Worker over fixture
python unit_ai_service.py --source-id cam-tabletop-photo

# 3. Run Day 15 acceptance demonstration
python demo_day15.py

# 4. Run automated tests (22 tests):
pytest tests/ -v
```

### 4.3 Module 3: Domain Fusion & Spatial Risk

```powershell
cd "Module-3"

# 1. Start Domain Fusion Microservice
python run_server.py --port 8003

# 2. Run Live Multi-Dataset Fusion Demo
python run_demo.py

# 3. Run automated tests (23 tests, including E2E pipeline):
pytest tests/ -v
```

---

## 5. End-to-End Pipeline Execution

### Local Standalone Mode
Runs the complete flow without requiring NATS or network daemon:
```powershell
python run_pipeline.py --image "Module 2/data/tabletop_lab_scene.jpg" --conf 0.25
```

### Live NATS JetStream Streaming Mode
Connects to the native NATS broker on port 4222 and streams messages on `hev.v1.source.frame`, `hev.v1.unit.event`, and `hev.v1.domain.alert`:
```powershell
python run_pipeline.py --publish-nats --nats-url "nats://127.0.0.1:4222"
```

---

## 6. Running the Automated Test Suite

To run all 71 tests across all three modules with a single unified report:
```powershell
python run_all_tests.py
```

Expected output:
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

---

## 7. Troubleshooting & Common Questions

**Q: Why do Module 1 live dataset tests show as SKIPPED?**  
A: Large multi-gigabyte dataset archives (MOT17, VisDrone trainset) are kept in `../Datasets/` and gitignored per project policy. If the full 7 GB VisDrone archive is not placed locally, the tests skip gracefully while all synthetic and fixture tests pass.

**Q: Can I run without GPU?**  
A: Yes! Module 2 runs CPU baseline YOLOv8n inference in under 50ms per frame. GPU execution is optional and supported when available.

**Q: How does Module 4 integrate with Module 3?**  
A: Module 4 simply subscribes to `hev.v1.domain.alert` or queries `GET http://127.0.0.1:8003/alerts/active` on Module 3 to receive explainable `DomainAlert`s with bound evidence hashes.


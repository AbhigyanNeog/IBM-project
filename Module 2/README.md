# Module 2 — Unit AI and Local Event Production

> **Part of:** Hierarchical AI System for Live Multi-Source Spatial Intelligence and Human-Approved Planning  
> **Module Owner:** Student 2  
> **Status:** 15-Day Laptop MVP **100% COMPLETE & VERIFIED** (Day 15 Demo Passed)

---

## 1. Module Role and Interface Contract

Module 2 transforms raw per-camera video streams into structured, local observations (`UnitEvent`). It operates completely **independently** from upstream camera acquisition (Module 1) and integration bus (Module 6) by consuming deterministic replay fixtures conforming to the frozen v1 contract envelope.

```
+-------------------------------------------------------------------------+
|                               MODULE 2 PIPELINE                         |
|                                                                         |
|  [SourceFrame] ---> [Security Gate] ---> [UnitDetector (CPU/GPU)]       |
|  (Stream/Replay)    - Authorization      - YOLOv8n (Weights SHA-256)    |
|                     - SHA-256 Integrity  - Approved classes only        |
|                                                     |                   |
|                                                     v                   |
|  [UnitEvent]   <--- [Local Rules]   <--- [IOUTracker]                   |
|  (Lineage to        - ROI Intrusion      - Stable track IDs             |
|   Parent Frame)     - Dwell Limit        - Restart-safe namespacing     |
|                                                                         |
|  + [Privacy-Safe Preview] (Auto-blurs human regions, zero face storage) |
|  + [ServiceHealth]        (Publishes status & latency percentiles)      |
+-------------------------------------------------------------------------+
```

### Inbound & Outbound Contracts

| Message | In/Out | NATS Subject / JSONL | Key Fields |
|---|---|---|---|
| `SourceFrame` | Consumed (M1 -> M2) | `hev.v1.source.frame` | `event_id`, `source_id`, `captured_at`, `frame_ref`, `sequence`, `checksum`, `authorization_status` |
| `UnitEvent` | Produced (M2 -> M3/5/6) | `hev.v1.unit.event` | `event_id`, `parent_frame_id`, `model_id`, `model_hash`, `class`, `track_id`, `confidence`, `region`, `observed_at`, `local_condition` |
| `ServiceHealth` | Produced (M2 -> M6) | `hev.v1.service.health`| `event_id`, `service_id`, `state`, `version`, `checked_at`, `details` |

---

## 2. Compulsory Requirements Satisfied

Per the team specification:
- **Documented local start command:** `python unit_ai_service.py --source-id cam-tabletop-photo`
- **Documented health endpoint:** `python health_server.py --port 8002` (serves `GET /health` and `GET /metrics`)
- **Documented contract test command:** `pytest tests/ -v` (14/14 tests pass)
- **One-command Day 15 acceptance demo:** `python demo_day15.py`

---

## 3. Quickstart & Verification Guide

### Setup
```bash
# 1. Activate virtual environment
..\venv\Scripts\activate   # (Windows) or source venv/bin/activate

# 2. Verify requirements
pip install -r requirements.txt
```

### Run Day 15 Acceptance Demo (All-in-One)
```bash
python demo_day15.py
```
*Executes fixture verification, inference pipeline, mock Module 3 contract check, precision/recall benchmark, and TorchScript offline equivalence.*

### Run Automated Contract & Unit Tests
```bash
pytest tests/ -v
```
*Validates schemas, checksum rejection, restart-safe track IDs, ROI rules, dwell limits, and end-to-end integration.*

### Run Health Server & Check Status
```bash
# Terminal 1: Start health server daemon
python health_server.py --port 8002

# Terminal 2: Probe health status
curl http://127.0.0.1:8002/health
curl http://127.0.0.1:8002/metrics

# Or verify via CLI flag:
python health_server.py --check
```

---

## 4. Replay Fixtures and Evaluation Suite

Module 2 includes deterministic fixtures and labelled ground truth annotations so work proceeds with zero dependence on hardware cameras or upstream students:

| Fixture Name | Type | Description |
|---|---|---|
| `cam-tabletop-photo` | Real Photo Replay | High-resolution laboratory tabletop scene with permitted classes (`bottle`, `bag`, `chair`). |
| `tabletop-demo` | Animated Synthetic | 60 frames of moving bottle, box, chair, and bag with exact bounding box ground truth. |
| `robustness-suite` | Stress Test | Injected low light (55% dim), partial occlusion, camera jitter, frame drops, and unauthorized frame rejection. |

### Generate / Regenerate Fixtures
```bash
python generate_fixtures.py --all
```

### Run Evaluation & Threshold Sweep
```bash
python evaluate.py --source-id cam-tabletop-photo --sweep
```
Outputs:
- Markdown Benchmark Report: `docs/BENCHMARK_REPORT.md`
- Machine-Readable Metrics: `data/metrics/evaluation_report.json`

---

## 5. Measured Performance Summary (Laptop CPU Baseline)

Tested on Intel Core i5-1335U (CPU baseline):

| Metric | Measured Value | Standard Target | Assessment |
|---|---|---|---|
| **Precision** | **76.4%** | > 75.0% | PASS |
| **Recall** | **75.6%** | > 70.0% | PASS |
| **F1-Score** | **76.0%** (at optimal threshold 0.45) | > 75.0% | PASS |
| **Latency (p50)** | **134.5 ms** | < 300 ms | PASS |
| **Latency (p95)** | **259.2 ms** | < 500 ms | PASS |
| **Throughput** | **4.5 – 12.0 FPS** | 1 – 5 FPS | PASS |
| **Offline Runtime Equivalence** | Max divergence: **0.0226** | < 0.05 | PASS (TorchScript) |

---

## 6. Privacy & Ethical Boundaries

1. **Surveillance Prohibited:** No face recognition, re-identification, or named-person identification is implemented or permitted.
2. **Class Filtering:** Model outputs are strictly filtered to the approved demonstration vocabulary (`box`, `bag`, `bottle`, `chair`, `lab_equipment`).
3. **Automatic Privacy Shield:** The `--save-preview` option automatically detects and applies Gaussian blur over human regions before saving preview frames (`data/previews/`).

---

## 7. Deliverables Index

- `unit_ai_service.py` — Core inference and event publisher.
- `detector.py` — CPU/GPU YOLOv8 detector with SHA-256 weights caching.
- `tracker.py` — Restart-safe IOU tracker.
- `rules.py` — Region of interest (ROI) and anomaly rule engine.
- `evaluate.py` — Ground truth evaluation and confidence sweep.
- `mock_domain_fusion_consumer.py` — Downstream Module 3 contract verifier.
- `health_server.py` — HTTP `/health` and `/metrics` service.
- `export_offline_runtime.py` — TorchScript offline export and tolerance checker.
- `docs/MODEL_CARD.md` — Complete software provenance and license record.
- `docs/BENCHMARK_REPORT.md` — Generated benchmark evaluation report.
- `tests/` — Complete unit, contract, and integration test suite.

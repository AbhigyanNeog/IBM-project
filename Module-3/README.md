# Module 3: Local/Domain AI (Domain Fusion & Explainable Risk)

**Owner**: Neal Sebastian (Student 3 | Reg. No. 2462520)  
**Research Partnership Trial**: CHRIST University × MAH Quantum (NATO Commercial & Government Entity [8066Y])  
**Project**: Dual-Compliant, Air-Gapped Hierarchical AI System for Live Multi-Source Spatial Intelligence, Threat Assessment, and Human-Approved Operational Planning

---

## 1. Module Overview & Responsibilities

Module 3 sits at the **Domain level of the AI hierarchy**. Its primary purpose is to:
1. **Spatiotemporally cluster Unit AI detections** (`UnitEvent` from Module 2) across multiple camera streams.
2. **Execute Provenance-Weighted Multi-Source Evidence Fusion**, integrating camera health (`SourceHealth` from Module 1) and exponential freshness decay.
3. **Decouple Operational Risk from Evidential Confidence**, ensuring high-severity scenarios with low certainty are escalated appropriately.
4. **Detect and resolve contradictions** (e.g. one camera detects target, another reports clear ground) and penalize false certainty.
5. **Synthesize Explainable Justifications & Evidence Lineage Graphs**, binding each alert to exact parent frame and unit event identifiers.
6. **Manage Dynamic Alert Lifecycles & Expiry (TTL)**, automatically downgrading alerts if supporting cameras disconnect.
7. **Publish schema-compliant Domain Alerts** (`DomainAlert`) on NATS JetStream (`hev.v1.domain.alert`) for Central AI (Module 4) and God's Eye View (Module 5).

---

## 2. Standardized Module Interface Commands

| Requirement | Command / URL | Description |
| :--- | :--- | :--- |
| **Local Start Command** | `uvicorn src.main:app --host 0.0.0.0 --port 8003` | Starts the service & NATS listener |
| **Health Endpoint** | `GET http://localhost:8003/health` | Returns `ServiceHealthPayload` (status, active alerts, uptime) |
| **Contract Test Command** | `pytest tests/test_contracts.py -v` | Validates against shared JSON Schemas |
| **Full Test Suite** | `pytest tests/ -v` | Executes contract, pipeline, and dropout tests |
| **Ablation Benchmark** | `python benchmarks/run_ablation_study.py` | Runs comparative evaluation against baseline |

---

## 3. Data Flow & Interface Contracts

```
[Module 1: Ingestion]  ──(SourceHealth: hev.v1.source.health)──┐
                                                               ▼
[Module 2: Unit AI]    ──(UnitEvent:    hev.v1.unit.event)   ──► [MODULE 3: DOMAIN FUSION]
                                                               │
                                                               ├──► [Module 4: Central AI]
                                                               └──► [Module 5: God's Eye View]
                                                                    (DomainAlert: hev.v1.domain.alert)
```

### Ingested Events:
* `hev.v1.unit.event`: Object bounding boxes, track IDs, detection confidence, class, observation timestamp, model hash.
* `hev.v1.source.health`: Ingestion status (`HEALTHY`, `DEGRADED`, `DISCONNECTED`), frame rate, drop count.

### Emitted Events:
* `hev.v1.domain.alert`: `alert_id`, `supporting_event_ids`, `contradicting_event_ids`, `risk_level`, `risk_score`, `confidence`, `explanation`, `missing_evidence`, `evidence_hash`, `valid_until`.

---

## 4. Dataset Citations & Licences

In accordance with Ground Rule 1:
1. **VisDrone2019 Dataset**: Drone aerial imagery and video object detection/tracking benchmark. Used for multi-view object sequence simulation. [License: Non-commercial research / Academic].
2. **MOT17 Benchmark**: Multi-object tracking benchmark footage for verifying edge tracking and time-window alignment. [License: CC-BY-NC-SA 4.0].
3. **Synthetic Tabletop Scenario**: Simulated multi-camera lab room setup monitoring permitted objects (backpacks, boxes, bottles, equipment) with zero personal identity data.

---

## 5. Quickstart & Local Setup

```bash
# 1. Navigate to module directory
cd services/domain-fusion

# 2. Create and activate virtual environment
python -m venv .venv
# Windows:
.venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run contract tests
pytest tests/ -v

# 5. Run ablation study
python benchmarks/run_ablation_study.py

# 6. Start the service
python src/main.py
```

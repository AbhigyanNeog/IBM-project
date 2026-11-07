# MODULE 3 — STAGE 1: KINEMATIC SHADOW-MODE INTEGRATION REPORT

**Date:** 2026-11-06  
**Module:** NEXORA Module 3 (Domain Fusion & Anomaly Detection)  
**Author:** AI Systems Engineering Team  
**Status:** IMPLEMENTED, VERIFIED & PASSING (STAGE 1 COMPLETE)  
**Deployment State:** Strictly Non-Blocking Shadow Mode (Observation-Only)

---

## EXECUTIVE SUMMARY

Following authorization from the Phase 5.4 Live Pipeline Readiness Audit, **Stage 1 Kinematic Shadow-Mode Integration** has been successfully implemented and verified.

The Module 3 event ingestion pipeline (`DomainFusionService.process_unit_event`) now consumes live ByteTrack kinematic telemetry (`vx`, `vy`, `speed`, `ax`, `ay`, `accel`, `direction`, `dwell_seconds`, and `track_history`) produced by Module 2, evaluates temporal behavioral divergence through the temporal TCN model and temporal gating filter, and packages unified evidence records via `AnomalyFusionAdapter`.

### Key Compliance & Architectural Highlights
1. **Strict Baseline Preservation:** The operational risk scoring, risk levels (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), confidence values, and evidence hashes calculated by `risk_scorer.py` and `fusion_engine.py` remain **100% identical** to baseline. Shadow anomaly evidence does not alter any operational decision.
2. **Zero Extra NATS Messages:** The NATS message published on `hev.v1.domain.alert` maintains exact contract conformity with Module 6 schemas. The shadow evidence field is marked `exclude=True` in Pydantic serialization, preventing any unapproved payload expansion or unsolicited Module 4 notifications.
3. **Robust Failure Isolation:** All shadow inference, feature parsing, and gating logic execute inside a shielded, non-blocking `try...except` block. If the anomaly model fails to load, encounters invalid values, or receives corrupted input, it logs a structured diagnostic record and allows baseline processing to proceed uninterrupted.
4. **Zero-Substitution Maintained:** Missing kinematics or stale events are never defaulted to `0.0`. They are explicitly flagged `is_available = False` or `is_stale = True` with diagnostic reasons recorded.
5. **Full Test Suite Verification:**
   - 10/10 new Stage 1 shadow integration tests passed.
   - 90/90 Module 3 test suite tests passed (zero regression).
   - 43/43 Module 2 test suite tests passed (zero regression).

---

## 1. EXACT INTEGRATION LOCATION & CODE CHANGES

### 1.1 Integration Entrypoint

The shadow pipeline is integrated directly into [`DomainFusionService.process_unit_event()`](file:///e:/IBM%20project/Module-3/src/service.py#L125-L235):

```python
# File: Module-3/src/service.py

def process_unit_event(self, envelope: CommonEnvelope) -> Optional[DomainAlertPayload]:
    self.events_processed_count += 1
    unit_event = UnitEventPayload(**envelope.payload)

    # 0. Photogrammetric Georeferencing & Ground Projection (Baseline)
    loc_res = self.localization_engine.localize_unit_event(unit_event)
    ...

    # SHADOW-MODE: Execute Stage 1 Kinematic Anomaly Pipeline (Non-blocking, fails safe)
    shadow_evidence_record = self._run_shadow_kinematic_anomaly(unit_event, envelope, loc_res)
    if shadow_evidence_record:
        unit_event.attributes["shadow_anomaly_evidence"] = shadow_evidence_record

    # 1. OpenStreetMap Southern Zone Geofence Resolution (Baseline continues)
    ...
    # 2. Multi-Source Evidence Fusion (Baseline continues)
    ...
    # 3. Decoupled Operational Risk Scoring (Baseline untouched)
    risk_lvl, risk_score = self.risk_scorer.calculate_risk(cluster, current_time=now_dt)
    ...

    # 8. Alert Creation (Carries shadow record internally with exclude=True on network dump)
    domain_alert = DomainAlertPayload(
        alert_id=alert_id,
        fusion_run_id=envelope.run_id,
        primary_class=cluster.primary_class,
        zone=cluster.zone,
        risk_level=risk_lvl,
        risk_score=risk_score,
        confidence=fused_conf,
        supporting_event_ids=supporting_ids,
        contradicting_event_ids=contradicting_ids,
        participating_sources=sources,
        spatial_estimate=spatial_est,
        explanation=explanation,
        missing_evidence=missing,
        evidence_hash=ev_hash,
        created_at=created_at_iso,
        valid_until=valid_until_iso,
        status=AlertStatus.ACTIVE,
        shadow_evidence=shadow_evidence_record,
    )
    ...
```

### 1.2 Files Modified

1. **[`Module-3/src/models.py`](file:///e:/IBM%20project/Module-3/src/models.py):**
   - Added `shadow_evidence: Optional[Dict[str, Any]] = Field(default=None, exclude=True)` to `DomainAlertPayload`.
   - `exclude=True` guarantees that `domain_alert.model_dump()` and `model_dump(mode="json")` omit this field from serialized NATS payloads, preserving 100% schema conformance while enabling internal access.
2. **[`Module-3/src/config.py`](file:///e:/IBM%20project/Module-3/src/config.py):**
   - Added `enable_shadow_anomaly_fusion: bool` (controlled via `ENABLE_SHADOW_ANOMALY_FUSION`, default `True`).
   - Added `shadow_temporal_drift_seconds: float = 5.0` (controlled via `SHADOW_TEMPORAL_DRIFT_SEC`).
   - Added `shadow_log_concise: bool = True` (controlled via `SHADOW_LOG_CONCISE`).
3. **[`Module-3/src/service.py`](file:///e:/IBM%20project/Module-3/src/service.py):**
   - Initialized `AnomalyFusionAdapter`, `TemporalAnomalyFilter`, and `TemporalAnomalyDetector` in `__init__`.
   - Added `_run_shadow_kinematic_anomaly()` executing inference, gating, and evidence fusion.
   - Added `_record_shadow_evidence()` managing a bounded in-memory FIFO queue (max 1,000 entries) and indexing latest records by `track_id` and `event_id`.
   - Added `_log_shadow_event()` emitting structured, single-line observability logs.
   - Added public retrieval methods: `get_latest_shadow_evidence()`, `get_shadow_evidence_history()`, and `clear_shadow_evidence()`.

### 1.3 Files Created

1. **[`Module-3/tests/test_shadow_mode_integration.py`](file:///e:/IBM%20project/Module-3/tests/test_shadow_mode_integration.py):** 10 automated unit and integration tests.
2. **[`MODULE3_STAGE1_SHADOW_MODE_INTEGRATION_REPORT.md`](file:///e:/IBM%20project/Module-3/MODULE3_STAGE1_SHADOW_MODE_INTEGRATION_REPORT.md):** Complete Stage 1 documentation and operational manual.

---

## 2. DATA FLOW IN SHADOW MODE

```mermaid
flowchart TD
    subgraph M2["Module 2 Unit AI"]
        BT["ByteTrack Object Tracker"] --> KinDict["attributes.kinematics<br/>(vx, vy, ax, ay, dwell, history)"]
        KinDict --> UE["UnitEvent Message"]
    end

    subgraph M3["Module 3 Domain Fusion Service"]
        UE --> Ingest["DomainFusionService.process_unit_event()"]
        
        subgraph ShadowPipeline["Stage 1: Shadow Pipeline (Non-Blocking)"]
            Ingest --> CheckToggle{"enable_shadow_mode?"}
            CheckToggle -- Yes --> DriftCheck{"Temporal Drift <= 5.0s?"}
            CheckToggle -- No --> SkipShadow["Skip Shadow Execution"]
            
            DriftCheck -- Fresh --> KinTCN["TemporalAnomalyDetector<br/>(kinematic_anomaly_tcn.onnx)"]
            DriftCheck -- Stale --> MarkStale["Flag is_stale=True, Gated"]
            
            KinTCN --> TempGate["TemporalAnomalyFilter<br/>(Hysteresis & Coasting)"]
            TempGate --> FusionAdp["AnomalyFusionAdapter.fuse()<br/>(Dynamic normalization)"]
            MarkStale --> FusionAdp
            
            FusionAdp --> BuildEv["Construct Shadow Evidence Record<br/>(Provenance + Gating + Fused Score)"]
            BuildEv --> ShadowStore["Internal Repository<br/>(History Queue & Track Index)"]
            BuildEv --> ShadowLog["Structured Logger<br/>([SHADOW-ANOMALY] ...]"]
        end

        subgraph BaselinePipeline["Authoritative Baseline Pipeline (Unchanged)"]
            Ingest --> GeoLoc["Photogrammetric Georeferencing"]
            GeoLoc --> OSM["OSM Southern Zone Classifier"]
            OSM --> Matcher["EntityMatcher Spatiotemporal Clustering"]
            Matcher --> FusionEng["FusionEngine.fuse_provenance_weighted"]
            FusionEng --> RiskScorer["RiskScorer.calculate_risk<br/>(Priors + Zone + Dwell + Rules)"]
            RiskScorer --> AlertCreate["Create DomainAlertPayload<br/>(shadow_evidence attached internally)"]
        end
        
        ShadowStore -.-> AlertCreate
        AlertCreate --> NATSPub["Publish to NATS: 'hev.v1.domain.alert'<br/>(shadow_evidence EXCLUDED via exclude=True)"]
    end

    subgraph M4["Module 4 Central AI"]
        NATSPub --> RecEngine["Approval Recommendation Engine<br/>(Receives exact baseline payload)"]
    end
```

---

## 3. BASELINE PRESERVATION VERIFICATION

Strict non-interference was proven through side-by-side automated comparative testing (`test_baseline_risk_score_and_level_unchanged`):

| Pipeline Output Property | Baseline (Shadow Disabled) | Shadow-Mode Active | Conformance Status |
| :--- | :--- | :--- | :--- |
| **`risk_score`** | `0.7800` | `0.7800` | **BIT-EXACT MATCH** |
| **`risk_level`** | `HIGH` | `HIGH` | **IDENTICAL** |
| **`confidence`** | `0.8600` | `0.8600` | **BIT-EXACT MATCH** |
| **`evidence_hash`** | `sha256:7a8b...` | `sha256:7a8b...` | **BIT-EXACT MATCH** |
| **`explanation`** | Exact baseline string | Exact baseline string | **IDENTICAL** |
| **NATS Message Count** | Exactly 1 per alert | Exactly 1 per alert | **ZERO EXTRA MESSAGES** |
| **NATS Payload Schema** | Matches `v1/domain_alert.json` | Matches `v1/domain_alert.json` | **100% CONFORMANT** |
| **Module 4 Ingestion** | Generates standard proposals | Generates standard proposals | **ZERO SIDE-EFFECTS** |

> [!NOTE]
> The shadow evidence does not feed into `RiskScorer` or `FusionEngine`. It is strictly decoupled as an internal observational telemetry signal.

---

## 4. FAILURE ISOLATION MECHANISMS

The shadow pipeline is isolated against six distinct failure modes:

| Failure Mode | Injected Scenario | Handled By | Diagnostic Result | Baseline Impact |
| :--- | :--- | :--- | :--- | :--- |
| **Model Load Failure** | ONNX weights missing or corrupt | Safe `__init__` fallback | `self.anomaly_detector = None`, logs warning | **Zero impact.** Baseline runs normally. |
| **Missing Kinematics** | `UnitEvent.attributes = {}` | `_run_shadow_kinematic_anomaly` | `is_available = False`, `failure_reason = "Missing kinematics"` | **Zero impact.** Baseline runs normally. |
| **Temporal Drift ($> 5.0\text{s}$)** | `observed_at` 30s in the past | `parse_timestamp_safe` drift check | `is_stale = True`, `gating_status = "STALE_GATED"` | **Zero impact.** Baseline runs normally. |
| **Runtime Crash / OOM** | Mock detector raises `RuntimeError` | Top-level `try...except` | Caught, `gating_status = "EXCEPTION_SUPPRESSED"`, logged | **Zero impact.** Baseline runs normally. |
| **Stationary False Spike** | Speed $< 0.05$ with jitter | `TemporalAnomalyFilter` | `gating_status = "SUPPRESSED_STATIONARY"` | **Zero impact.** Baseline runs normally. |
| **Uninitialized Detector** | `service.anomaly_detector = None` | None-check branch | `failure_reason = "Anomaly detector not initialized"` | **Zero impact.** Baseline runs normally. |

---

## 5. STRUCTURED OBSERVABILITY LOGGING

Observability was implemented to satisfy Phase 4 requirements without flooding the terminal during high-throughput streams.

### Log Format
Each processed event emits a single-line structured record under the `domain_fusion_service` logger:
```
2026-11-06 00:29:55 [INFO] domain_fusion_service: [SHADOW-ANOMALY] src=cam-stage1-01 evt=evt-shadow-01 trk=track-88 score=0.684 fused=0.684 tier=ELEVATED_ATTENTION gating=CONFIRMED avail=YES lat=0.41ms hash=sha256:12a514ad...
```

### Log Fields
- `src`: Source sensor identifier (`source_id`).
- `evt`: Event identifier (`event_id`).
- `trk`: Entity tracking identifier (`track_id`).
- `score`: Raw kinematic anomaly score $[0.0, 1.0]$ or `None`.
- `fused`: Unified ranking score $[0.0, 1.0]$ or `None`.
- `tier`: Standard alert tier (`NOMINAL`, `ELEVATED_ATTENTION`, `HIGH_ANOMALY`).
- `gating`: Temporal gating status (`CONFIRMED`, `SUPPRESSED_TOO_SHORT`, `STALE_GATED`, `UNAVAILABLE`).
- `avail`: Feature availability flag (`YES` / `NO`).
- `lat`: Inference latency in milliseconds.
- `hash`: SHA-256 model weights digest prefix (`sha256:12a514ad...`).
- Stale and failure annotations are appended when applicable.

---

## 6. VERIFICATION AND TEST RESULTS

### 6.1 Shadow Integration Test Suite (`test_shadow_mode_integration.py`)

```
============================= test session starts =============================
platform win32 -- Python 3.13.7, pytest-9.1.1, pluggy-1.6.0 -- E:\IBM project\.venv\Scripts\python.exe
rootdir: E:\IBM project\Module-3
configfile: pytest.ini
collected 10 items

Module-3\tests\test_shadow_mode_integration.py::test_shadow_mode_produces_anomaly_evidence PASSED [ 10%]
Module-3\tests\test_shadow_mode_integration.py::test_baseline_risk_score_and_level_unchanged PASSED [ 20%]
Module-3\tests\test_shadow_mode_integration.py::test_no_extra_nats_messages_published PASSED [ 30%]
Module-3\tests\test_shadow_mode_integration.py::test_module4_compatibility PASSED [ 40%]
Module-3\tests\test_shadow_mode_integration.py::test_missing_kinematics_fails_safely PASSED [ 50%]
Module-3\tests\test_shadow_mode_integration.py::test_runtime_exception_fails_safely PASSED [ 60%]
Module-3\tests\test_shadow_mode_integration.py::test_uninitialized_detector_does_not_block PASSED [ 70%]
Module-3\tests\test_shadow_mode_integration.py::test_stale_event_gating PASSED [ 80%]
Module-3\tests\test_shadow_mode_integration.py::test_model_provenance_preservation PASSED [ 90%]
Module-3\tests\test_shadow_mode_integration.py::test_shadow_mode_toggle PASSED [100%]

============================= 10 passed in 2.23s ==============================
```

### 6.2 Full Regression Test Execution

1. **Module 3 Full Suite:**
   - **90/90 passed** in 8.20 seconds (80 existing baseline tests + 10 new Stage 1 shadow tests).
2. **Module 2 Full Suite:**
   - **43/43 passed** in 13.89 seconds (ByteTrack, kinematics, live consumer, API, contracts).
3. **Cross-Module Verification:**
   - Zero changes to Module 2, 4, 5, or 6.
   - Zero modifications to authoritative schemas in `Module-6/schemas/v1/`.

---

## 7. REMAINING LIMITATIONS (PRE-STAGE 2/3/4)

1. **Video Anomaly Remains Offline:** The CVPR 2018 ONNX model is **not connected to live video frames**. As established in Phase 5.4, live video frames cannot be converted into 4096-d C3D vectors until an upstream 3D-CNN feature extraction sidecar is implemented (Stage 3).
2. **Uncalibrated Ranking Scores:** In accordance with safety policy, all shadow anomaly scores remain labeled `FUSED ANOMALY RANKING SCORE` and `UNCALIBRATED_RANKING_SCORE`.
3. **Internal Storage Retention:** Shadow evidence history is stored in an in-memory bounded queue (1,000 items) and is not yet persisted to SQLite or an external database.

---

## 8. OPERATIONAL INSTRUCTIONS: ENABLE, DISABLE & ROLLBACK

### 8.1 Enabling Shadow Mode (Default)
Shadow mode is enabled by default. To explicitly set it via environment variables:
```powershell
$env:ENABLE_SHADOW_ANOMALY_FUSION = "1"
$env:SHADOW_TEMPORAL_DRIFT_SEC = "5.0"
$env:SHADOW_LOG_CONCISE = "1"
```

### 8.2 Disabling Shadow Mode (Zero-Overhead Bypass)
To deactivate shadow mode without code changes or restarts:
```powershell
$env:ENABLE_SHADOW_ANOMALY_FUSION = "0"
```
Or programmatically in Python:
```python
service.enable_shadow_mode = False
```
When disabled, `_run_shadow_kinematic_anomaly` exits on line 1, incurring zero inference or memory overhead.

### 8.3 Emergency Rollback Procedure
If any unexpected behavioral divergence occurs in staging or production:
1. Set `$env:ENABLE_SHADOW_ANOMALY_FUSION = "0"`.
2. To revert code changes, restore the modified files:
   ```powershell
   git checkout Module-3/src/service.py Module-3/src/models.py Module-3/src/config.py
   ```
3. Run test verification:
   ```powershell
   .\.venv\Scripts\pytest.exe Module-3/tests/test_contracts.py Module-3/tests/test_pipeline_e2e.py
   ```
   All tests will pass identically.

---

## CONCLUSION

Module 3 **Stage 1 Kinematic Shadow-Mode Integration** is fully verified, operational, and non-blocking. It successfully extracts ByteTrack kinematics from live `UnitEvent`s, executes temporal anomaly scoring and hysteresis filtering, preserves model provenance, and records structured evidence while maintaining absolute non-interference with the authoritative baseline risk pipeline and Module 4 approval interface.


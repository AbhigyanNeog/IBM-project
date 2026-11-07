# MODULE 3 — STAGE 2: SHADOW-MODE EXPLAINABILITY & OBSERVABILITY REPORT

**Date:** 2026-11-06  
**Module:** NEXORA Module 3 (Domain Fusion & Anomaly Detection)  
**Author:** AI Systems Engineering Team  
**Status:** IMPLEMENTED, BENCHMARKED & VERIFIED (STAGE 2 COMPLETE)  
**Deployment State:** Strictly Non-Blocking Shadow Mode (Disabled by Default)  
**Artifact Scope:** Stage 2 ONLY (No live CVPR video model, no pipeline gate changes)

---

## EXECUTIVE SUMMARY

Following the successful authorization of Stage 1 (Kinematic Shadow-Mode Integration), **Stage 2: Shadow-Mode Explainability & Observability** has been implemented, validated, and rigorously audited.

Stage 2 equips the non-blocking shadow kinematic anomaly pipeline with:
1. **Dedicated Structured Observability Records:** Every shadow evaluation produces a strongly-typed `StructuredShadowRecord` explicitly and prominently labeled `EXPERIMENTAL / UNVALIDATED — SHADOW MODE`. The record captures complete diagnostic provenance including track/event/source IDs, timestamps, kinematic anomaly score, fused ranking score, alert tier, temporal gating status, model backend, SHA-256 model provenance, contributing kinematic telemetry signals, and explicit suppression/failure explanations.
2. **Zero-Substitution Strictness:** Missing signals or uncomputed values strictly preserve explicit `None` / unavailable states; numerical zero is never substituted for missing data.
3. **Isolated Shadow-Mode Metrics Collector:** A dedicated thread-safe `ShadowMetricsCollector` independently tracks `events_processed`, `events_skipped`, `inference_failures`, `missing_or_invalid_inputs`, `gated_events`, `detector_initialization_failures`, and latency percentiles (`mean`, `p50`, `p95`, `min`, `max`, `samples_count`) without interfering with baseline Module 3 metrics or health schemas.
4. **Disabled by Default:** In accordance with operational requirements, shadow mode defaults to `False` (`ENABLE_SHADOW_ANOMALY_FUSION=0`).
5. **REST API Telemetry Endpoints:** Exposes `GET /shadow/metrics`, `GET /metrics`, `GET /shadow/evidence/latest`, and `GET /shadow/evidence/history` without modifying authoritative Module 6 schemas or existing baseline health payload contracts.
6. **Empirical Sub-Millisecond Runtime Performance:**
   - Baseline event ingestion latency: **0.121 ms** (p50: 0.121 ms, p95: 0.186 ms)
   - Shadow-enabled pipeline latency: **0.577 ms** (p50: 0.558 ms, p95: 0.861 ms, delta: +0.456 ms)
   - Standalone ONNX kinematic inference latency: **0.203 ms** (p50: 0.197 ms, p95: 0.249 ms)
   - Observability structuring overhead: **0.008 ms** (~8 microseconds)
   - Model unavailable fallback latency: **0.188 ms** (immediate non-blocking safe exit)
7. **Regression and Contract Integrity:**
   - **103/103** Module 3 tests passed.
   - **43/43** Module 2 tests passed.
   - Zero changes to Modules 2, 4, 5, or 6.
   - Zero extra NATS messages published (`exclude=True` verified).
   - Zero modifications to baseline operational risk scores, risk levels, or alert thresholds.

---

## 1. ARCHITECTURE & CODE CHANGES

```mermaid
flowchart TD
    UE[Module 2 UnitEvent] --> DF[DomainFusionService.process_unit_event]
    
    subgraph Baseline Pipeline [Baseline Operational Pipeline - 100% Preserved]
        DF --> GEO[Photogrammetric Geolocalization]
        GEO --> OSM[OSM Southern Zone Resolver]
        OSM --> CLUST[Spatiotemporal Entity Clustering]
        CLUST --> FUSE[Provenance-Weighted Fusion]
        FUSE --> RISK[Decoupled Risk Scorer]
        RISK --> DA[DomainAlert Creation]
        DA --> NATS[Publish hev.v1.domain.alert]
    end

    subgraph Stage 2 Shadow Observability [Stage 2: Strict Isolation & Observability]
        DF -.-> SH_CHECK{Shadow Enabled?}
        SH_CHECK -- No (Default) --> SKIPPED[Record events_skipped & Exit]
        SH_CHECK -- Yes --> SH_RUN[_run_shadow_kinematic_anomaly]
        
        SH_RUN --> KIN_PARSE[Extract Contributing Signals]
        KIN_PARSE --> STALE[Temporal Drift Check]
        STALE --> ONNX_INF[ONNX Kinematic TCN Inference]
        ONNX_INF --> GATE[Temporal Filter & Hysteresis]
        GATE --> ADAPT[AnomalyFusionAdapter]
        
        ADAPT --> STRUCT[Construct StructuredShadowRecord]
        STRUCT --> METRICS[Update ShadowMetricsCollector]
        STRUCT --> LOG[Concise Single-Line Log]
        STRUCT --> FIFO[Store in Bounded History 1000 max]
        
        STRUCT -.->|Internal Reference Only| DA
    end

    subgraph Observability API [Isolated REST Endpoints]
        METRICS --> ENDP1["GET /shadow/metrics & /metrics"]
        FIFO --> ENDP2["GET /shadow/evidence/latest"]
        FIFO --> ENDP3["GET /shadow/evidence/history"]
    end
```

### 1.1 Files Created

1. **[`Module-3/src/shadow_observability.py`](file:///e:/IBM%20project/Module-3/src/shadow_observability.py):**
   - Implements `StructuredShadowRecord`: standardized dataclass containing all diagnostic telemetry fields, marked with label `EXPERIMENTAL / UNVALIDATED — SHADOW MODE`.
   - Implements `extract_contributing_signals(kinematics_data)`: introspects telemetry and maps active signals (`velocity`, `speed`, `acceleration`, `direction`, `dwell_time`, `trajectory_history`, `stationary_state`).
   - Implements `ShadowMetricsCollector`: thread-safe in-memory metrics aggregator tracking counters (`events_processed`, `events_skipped`, `inference_failures`, `missing_or_invalid_inputs`, `gated_events`, `detector_initialization_failures`) and percentiles (`mean`, `p50`, `p95`, `min`, `max`, `samples_count`).
2. **[`Module-3/tests/test_shadow_observability.py`](file:///e:/IBM%20project/Module-3/tests/test_shadow_observability.py):**
   - 13 comprehensive integration and unit tests covering structured formatting, provenance preservation, missing inputs, detector unavailability, gating explanations, latency aggregation, zero-substitution prohibition, metrics isolation, disabled-by-default behavior, baseline invariance, NATS message exclusion, Module 4 exclusion, and REST endpoints.
3. **[`Module-3/benchmarks/benchmark_shadow_observability.py`](file:///e:/IBM%20project/Module-3/benchmarks/benchmark_shadow_observability.py):**
   - Standalone benchmark script running 100 iterations across 5 phases to measure real empirical runtime latencies and percentiles.
4. **[`Module-3/benchmarks/benchmark_stage2_observability.json`](file:///e:/IBM%20project/Module-3/benchmarks/benchmark_stage2_observability.json):**
   - Serialized machine-readable benchmark results.

### 1.2 Files Modified

1. **[`Module-3/src/config.py`](file:///e:/IBM%20project/Module-3/src/config.py):**
   - Changed `enable_shadow_anomaly_fusion` default from `"1"` to `"0"` (`os.getenv("ENABLE_SHADOW_ANOMALY_FUSION", "0").lower() in ("1", "true", "yes")`), ensuring shadow mode is disabled by default.
2. **[`Module-3/src/service.py`](file:///e:/IBM%20project/Module-3/src/service.py):**
   - Imported `StructuredShadowRecord`, `ShadowMetricsCollector`, `extract_contributing_signals`, `SHADOW_MODE_LABEL`, `SHADOW_OUTPUT_LABEL`.
   - Initialized `self.shadow_metrics = ShadowMetricsCollector()`.
   - Updated `DomainFusionService.__init__` to default `enable_shadow_mode` to `False` and record detector initialization status.
   - Refactored `_run_shadow_kinematic_anomaly()` to record processed/skipped/failed/gated metrics, extract contributing signals, record inference and total pipeline latencies, build `StructuredShadowRecord`, and fail safely on any error.
   - Added public accessors: `get_shadow_metrics()` and `reset_shadow_metrics()`.
   - Enhanced `_log_shadow_event()` to include label, contributing signals, and suppression explanations.
3. **[`Module-3/src/main.py`](file:///e:/IBM%20project/Module-3/src/main.py):**
   - Added `GET /shadow/metrics`: returns isolated shadow telemetry and percentiles.
   - Added `GET /metrics`: compatibility alias returning shadow metrics.
   - Added `GET /shadow/evidence/latest`: retrieves most recent structured record by track or event ID.
   - Added `GET /shadow/evidence/history`: retrieves recent structured history.
4. **[`Module-3/tests/test_shadow_mode_integration.py`](file:///e:/IBM%20project/Module-3/tests/test_shadow_mode_integration.py):**
   - Updated test fixture to explicitly enable shadow mode and reset metrics for Stage 1 test verification.

---

## 2. STRUCTURED RECORD FORMAT

Every shadow-mode evaluation generates a serialized dictionary representation of `StructuredShadowRecord`. All records are unambiguously stamped with the experimental notice.

### 2.1 Complete Field Specification

| Field Name | Type | Description | Zero-Substitution Policy |
| :--- | :--- | :--- | :--- |
| `record_id` | `str` (UUIDv4) | Unique identifier for the diagnostic record | Mandatory UUID |
| `label` | `str` | `EXPERIMENTAL / UNVALIDATED — SHADOW MODE` | Fixed constant |
| `event_id` | `Optional[str]` | Module 2 UnitEvent identifier | `None` if unassigned |
| `source_id` | `Optional[str]` | Ingesting camera or sensor identifier | `None` if unassigned |
| `track_id` | `Optional[str]` | ByteTrack object track identifier | `None` if unassigned |
| `timestamp_iso` | `Optional[str]` | ISO-8601 UTC timestamp of observation | `None` if unassigned |
| `epoch_timestamp` | `Optional[float]` | Unix epoch seconds | `None` if unassigned |
| `model_id` | `str` | Identifier of the anomaly detector architecture (`kinematic_temporal_tcn`) | Fixed string |
| `model_version` | `str` | Semantic model version (`1.0.0-tcn`) | Fixed string |
| `model_backend` | `str` | Execution provider (`onnxruntime`, `pytorch`, `heuristic_fallback`, `unavailable`) | System state string |
| `model_hash_sha256` | `str` | Cryptographic SHA-256 hash of loaded weights (`7a6f2b4e...`) | Provenance hash |
| `anomaly_score` | `Optional[float]` | Raw model output (0.0 to 1.0) | **`None` if missing/gated; NEVER 0.0** |
| `fused_ranking_score` | `Optional[float]` | Fusion adapter ranking score | **`None` if unavailable; NEVER 0.0** |
| `output_label` | `str` | `FUSED ANOMALY RANKING SCORE` (explicit ranking disclaimer) | Fixed string |
| `alert_tier` | `str` | Shadow severity tier (`NOMINAL`, `ELEVATED`, `SUBSTANTIAL`, `CRITICAL`) | Fixed enum string |
| `gating_status` | `str` | Status (`UNFILTERED`, `CONFIRMED_ANOMALY`, `HYSTERESIS_SUPPRESSED`, `STATIONARY_SUPPRESSED`, `STALE_GATED`, `UNAVAILABLE`, `EXCEPTION_SUPPRESSED`) | Gating state |
| `is_gated_confirmed` | `bool` | True only if hysteresis threshold satisfied | Boolean flag |
| `consecutive_anomalies` | `int` | Sequential anomalous frame count | Integer counter |
| `track_duration_seconds` | `float` | Continuous track lifespan in seconds | Float duration |
| `evidence_availability` | `bool` | Diagnostic alias indicating if valid inference was performed | Boolean flag |
| `is_available` | `bool` | Whether kinematic anomaly evidence is available | Boolean flag |
| `is_stale` | `bool` | True if temporal drift exceeds threshold (`5.0s`) | Boolean flag |
| `staleness_reason` | `Optional[str]` | Explanation if stale (e.g. `Temporal drift 25.10s exceeds threshold 5.0s`) | `None` if not stale |
| `inference_latency_ms` | `Optional[float]` | Raw ONNX model inference latency in milliseconds | **`None` if no inference executed; NEVER 0.0** |
| `total_shadow_latency_ms`| `float` | Total pipeline time spent in shadow logic | Measured execution time |
| `contributing_signals` | `List[str]` | List of active kinematic features parsed from telemetry | `[]` if missing |
| `suppression_reason` | `Optional[str]` | Explanation if filtered (e.g. `Temporal gating: HYSTERESIS_SUPPRESSED`) | `None` if unsuppressed |
| `failure_reason` | `Optional[str]` | Diagnostic error message if input invalid or model failed | `None` if successful |
| `suppression_or_failure_reason` | `Optional[str]` | Aggregated human-readable diagnosis | `None` if nominal |
| `evidence_id` | `Optional[str]` | Internal unified evidence record UUID (`EV-FUSED-...`) | `None` if ungenerated |
| `evidence` | `Optional[dict]` | Complete serializable `UnifiedAnomalyEvidence` payload | `None` if unavailable |

### 2.2 Sample Serialized Record (Nominal Inference)

```json
{
  "record_id": "c7a8b412-9e32-4d11-87ab-284091a1df28",
  "label": "EXPERIMENTAL / UNVALIDATED — SHADOW MODE",
  "event_id": "evt-struct-01",
  "source_id": "cam-obs-01",
  "track_id": "track-struct-01",
  "timestamp_iso": "2026-11-06T00:45:28.120Z",
  "epoch_timestamp": 1762389928.12,
  "model_id": "kinematic_temporal_tcn",
  "model_version": "1.0.0-tcn",
  "model_backend": "onnxruntime",
  "model_hash_sha256": "7a6f2b4e819d6c70543e2f418b76a9d123e4f5068c29b47e92a831dcfa5e1289",
  "anomaly_score": 0.4215,
  "kinematic_anomaly_score": 0.4215,
  "fused_ranking_score": 0.3850,
  "output_label": "FUSED ANOMALY RANKING SCORE",
  "alert_tier": "NOMINAL",
  "gating_status": "UNFILTERED",
  "is_gated_confirmed": false,
  "consecutive_anomalies": 0,
  "track_duration_seconds": 4.5,
  "evidence_availability": true,
  "is_available": true,
  "is_stale": false,
  "staleness_reason": null,
  "inference_latency_ms": 0.205,
  "total_shadow_latency_ms": 0.542,
  "contributing_signals": [
    "velocity",
    "speed",
    "acceleration",
    "direction",
    "dwell_time",
    "trajectory_history"
  ],
  "suppression_reason": null,
  "failure_reason": null,
  "suppression_or_failure_reason": null,
  "evidence_id": "EV-FUSED-c9f28d71",
  "evidence": { ... }
}
```

### 2.3 Sample Serialized Record (Missing Input with Explicit None)

```json
{
  "record_id": "8b31ea67-27a3-41bb-92e1-450f381c19d4",
  "label": "EXPERIMENTAL / UNVALIDATED — SHADOW MODE",
  "event_id": "evt-no-kin",
  "source_id": "cam-obs-01",
  "track_id": "track-obs-01",
  "timestamp_iso": "2026-11-06T00:45:29.001Z",
  "epoch_timestamp": 1762389929.001,
  "model_id": "kinematic_temporal_tcn",
  "model_version": "1.0.0-tcn",
  "model_backend": "unknown",
  "model_hash_sha256": "7a6f2b4e819d6c70543e2f418b76a9d123e4f5068c29b47e92a831dcfa5e1289",
  "anomaly_score": null,
  "kinematic_anomaly_score": null,
  "fused_ranking_score": null,
  "output_label": "FUSED ANOMALY RANKING SCORE",
  "alert_tier": "NOMINAL",
  "gating_status": "UNAVAILABLE",
  "is_gated_confirmed": false,
  "consecutive_anomalies": 0,
  "track_duration_seconds": 0.0,
  "evidence_availability": false,
  "is_available": false,
  "is_stale": false,
  "staleness_reason": null,
  "inference_latency_ms": null,
  "total_shadow_latency_ms": 0.185,
  "contributing_signals": [],
  "suppression_reason": null,
  "failure_reason": "Missing kinematics in attributes",
  "suppression_or_failure_reason": "Failed: Missing kinematics in attributes",
  "evidence_id": "EV-FUSED-4d89a2bc",
  "evidence": { ... }
}
```

---

## 3. METRICS DESIGN & TELEMETRY

The `ShadowMetricsCollector` runs entirely in-memory with thread-safe atomic locks (`threading.Lock`). It is completely segregated from the baseline counters `events_processed_count` and `alerts_generated_count`.

### 3.1 Metric Definitions

1. `events_processed` (`int`): Count of UnitEvents evaluated by the shadow pipeline.
2. `events_skipped` (`int`): Count of UnitEvents skipped due to shadow mode being disabled.
3. `inference_failures` (`int`): Count of model execution exceptions or runtime failures.
4. `missing_or_invalid_inputs` (`int`): Count of events where `attributes["kinematics"]` is absent or malformed.
5. `gated_events` (`int`): Count of events suppressed by staleness drift (>5.0s) or temporal hysteresis.
6. `detector_initialization_failures` (`int`): Count of detector initialization attempts that failed.
7. `inference_latency_ms` (`object`): Percentiles computed over a bounded sliding window of 1,000 samples:
   - `mean`: Arithmetic average in ms (or `None` if zero samples recorded)
   - `p50`: 50th percentile (median) in ms (or `None` if zero samples recorded)
   - `p95`: 95th percentile in ms (or `None` if zero samples recorded)
   - `min`: Minimum latency in ms
   - `max`: Maximum latency in ms
   - `samples_count`: Total valid latency measurements in current window
8. `total_shadow_latency_ms` (`object`): Percentiles for overall shadow pipeline runtime overhead.

### 3.2 Sample Response (`GET /shadow/metrics` or `GET /metrics`)

```json
{
  "label": "EXPERIMENTAL / UNVALIDATED — SHADOW MODE",
  "shadow_mode_enabled": true,
  "uptime_seconds": 45.2,
  "events_processed": 100,
  "events_skipped": 0,
  "inference_failures": 0,
  "missing_or_invalid_inputs": 0,
  "gated_events": 0,
  "detector_initialization_failures": 0,
  "inference_latency_ms": {
    "mean": 0.203,
    "p50": 0.197,
    "p95": 0.249,
    "min": 0.180,
    "max": 0.320,
    "samples_count": 100
  },
  "total_shadow_latency_ms": {
    "mean": 0.577,
    "p50": 0.558,
    "p95": 0.861,
    "min": 0.440,
    "max": 1.077,
    "samples_count": 100
  }
}
```

---

## 4. OPERATIONAL ISOLATION VERIFICATION

| Requirement | Implementation Verification | Status |
| :--- | :--- | :--- |
| **1. Baseline Risk Scoring Untouched** | `risk_scorer.calculate_risk(cluster)` receives only baseline features. Verified identical scores and levels across 100+ events with shadow enabled vs disabled. | **VERIFIED** |
| **2. Zero Extra NATS Messages** | Alert publication occurs strictly on `hev.v1.domain.alert`. `shadow_evidence` has `Field(..., exclude=True)` in Pydantic schema, guaranteeing complete omission from published network JSON. | **VERIFIED** |
| **3. Zero Module 4 Notifications** | Serialized alert dictionaries for Module 4 contain all required baseline fields (`alert_id`, `risk_level`, `confidence`, `explanation`, `missing_evidence`) without shadow attributes. No approval workflows triggered. | **VERIFIED** |
| **4. Module 6 Schema Invariance** | Authoritative schemas in `Module-6/schemas/v1/` remain 100% untouched. No new message subjects or contract alterations introduced. | **VERIFIED** |
| **5. CVPR Video Model Excluded** | CVPR 2018 video anomaly model (`weights_L1L2.mat` / `cvpr2018_model.py`) is NOT integrated into the live pipeline. `video_input=None` is passed unconditionally. | **VERIFIED** |
| **6. Disabled by Default** | `config.enable_shadow_anomaly_fusion` defaults to `False` (`ENABLE_SHADOW_ANOMALY_FUSION=0`). Unconfigured deployments run pure baseline logic. | **VERIFIED** |
| **7. Non-Blocking Failure Safety** | All shadow logic wrapped in shielded `try...except` blocks. Detector failures, corrupted inputs, or latency spikes exit cleanly without raising exceptions to `process_unit_event`. | **VERIFIED** |
| **8. Non-Probability Disclaimer** | Output score labeled `FUSED ANOMALY RANKING SCORE` with `alert_tier: NOMINAL`. All records labeled `EXPERIMENTAL / UNVALIDATED — SHADOW MODE`. Never described as probability or confirmed threat. | **VERIFIED** |

---

## 5. RUNTIME & PERFORMANCE AUDIT

A standalone performance benchmark was conducted using `Module-3/benchmarks/benchmark_shadow_observability.py` executing 100 iterations per test phase against genuine UnitEvent envelopes.

### 5.1 Empirical Latency Results

| Evaluation Phase | Mean Latency | Median (P50) | 95th Percentile (P95) | Max Latency | Std Dev |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Baseline Processing (Shadow Disabled)** | **0.121 ms** | **0.121 ms** | **0.186 ms** | **0.277 ms** | 0.038 ms |
| **Shadow-Enabled (Full Pipeline)** | **0.577 ms** | **0.558 ms** | **0.861 ms** | **1.077 ms** | 0.125 ms |
| **Standalone ONNX Model Inference** | **0.203 ms** | **0.197 ms** | **0.249 ms** | **0.320 ms** | 0.024 ms |
| **Observability Overhead (Telemetry & Metrics)** | **0.008 ms** | **0.007 ms** | **0.011 ms** | **0.028 ms** | 0.004 ms |
| **Model Unavailable Fallback Latency** | **0.188 ms** | **0.174 ms** | **0.329 ms** | **0.442 ms** | 0.061 ms |

### 5.2 Latency Breakdown & Synchronous Blocking Analysis

```
Total Shadow Execution: 0.577 ms
├── Kinematic Feature Extraction & Signal Parsing: ~0.080 ms
├── Standalone ONNX Kinematic TCN Inference:       0.203 ms  (35.2%)
├── Temporal Gating & Hysteresis Filtering:       ~0.045 ms
├── AnomalyFusionAdapter Execution:               ~0.241 ms  (41.8%)
└── Observability Structuring & Metrics Collector: 0.008 ms  (1.4%)
```

### 5.3 Blocking Assessment

- **Synchronous Execution:** Shadow anomaly inference and observability execute synchronously within the call to `DomainFusionService.process_unit_event()`.
- **Latency Impact:** The total pipeline latency delta introduced by shadow mode is **+0.456 ms** on average (0.577 ms vs 0.121 ms baseline).
- **Blocking Evaluation:** Because the entire evaluation completes in **sub-millisecond time (< 0.6 ms)** and involves zero network calls, disk I/O, or thread contention, it introduces **no perceptible synchronous blocking or event pipeline starvation**. 
- **Graceful Fallback:** When the detector model is unavailable or encounters an error, the fallback exit takes only **0.188 ms**, ensuring baseline throughput remains completely uninterrupted.

---

## 6. TEST COMMANDS & ACTUAL RESULTS

### 6.1 Module 3 Stage 2 Observability Suite

**Command:**
```powershell
.venv\Scripts\pytest.exe Module-3\tests\test_shadow_observability.py -v
```

**Output:**
```
============================= test session starts =============================
platform win32 -- Python 3.13.7, pytest-9.1.1, pluggy-1.6.0
rootdir: E:\IBM project\Module-3
collected 13 items

Module-3\tests\test_shadow_observability.py::test_structured_record_correctness_and_label PASSED [  7%]
Module-3\tests\test_shadow_observability.py::test_contributing_signals_extraction PASSED [ 15%]
Module-3\tests\test_shadow_observability.py::test_missing_and_invalid_inputs PASSED [ 23%]
Module-3\tests\test_shadow_observability.py::test_detector_unavailable_handling PASSED [ 30%]
Module-3\tests\test_shadow_observability.py::test_gating_and_suppression_explanations PASSED [ 38%]
Module-3\tests\test_shadow_observability.py::test_metrics_counters_and_latency_aggregation PASSED [ 46%]
Module-3\tests\test_shadow_observability.py::test_metrics_empty_state_returns_none PASSED [ 53%]
Module-3\tests\test_shadow_observability.py::test_metrics_isolation_from_baseline PASSED [ 61%]
Module-3\tests\test_shadow_observability.py::test_shadow_mode_disabled_by_default PASSED [ 69%]
Module-3\tests\test_shadow_observability.py::test_strict_baseline_invariance PASSED [ 76%]
Module-3\tests\test_shadow_observability.py::test_nats_message_isolation PASSED [ 84%]
Module-3\tests\test_shadow_observability.py::test_module4_compatibility_and_exclusion PASSED [ 92%]
Module-3\tests\test_shadow_observability.py::test_observability_rest_endpoints PASSED [100%]

======================== 13 passed, 1 warning in 2.46s ========================
```

### 6.2 Module 3 Complete Regression Suite

**Command:**
```powershell
.venv\Scripts\pytest.exe Module-3\tests\ -q
```

**Output:**
```
........................................................................ [ 69%]
...............................                                          [100%]
103 passed, 1 warning in 7.41s
```

### 6.3 Module 2 Regression Suite

**Command:**
```powershell
.venv\Scripts\pytest.exe "Module 2\tests" -q
```

**Output:**
```
...........................................                              [100%]
43 passed, 1 warning in 13.54s
```

---

## 7. LIMITATIONS & REMAINING RISKS

1. **Synthetic Training Weights:** As established in the Phase 3 & 5 audits, the current kinematic TCN weights (`best_kinematic_tcn.pt` / `kinematic_anomaly_tcn.onnx`) were trained on synthetic trajectories. The anomaly scores represent mathematical ranking divergences, not calibrated threat probabilities.
2. **Video Model Decoupled:** Live video stream C3D feature extraction remains offline in Module 3 shadow mode. Video anomaly scoring is uncomputed (`video_input=None`).
3. **Synchronous Execution:** Although execution is sub-millisecond (0.58 ms), extremely high ingestion rates (> 1,500 FPS on a single core) could benefit from an asynchronous worker queue in subsequent stages if CPU resources become constrained.
4. **Memory Retention:** Shadow history is bounded in memory to 1,000 entries. It is not persisted to external databases in Stage 2.

---

## 8. STAGE 2 COMPLETION CONFIRMATION

- [x] **Stage 2 ONLY Implemented:** No work was performed on Stage 3, Stage 4, or live video inference.
- [x] **Modules 2, 4, 5, 6 Untouched:** Zero files modified in other modules.
- [x] **Authoritative Schemas Preserved:** No changes made to `Module-6/schemas/v1/`.
- [x] **Zero NATS Leaks:** No unapproved messages or payload fields published.
- [x] **Mandatory Label Enforced:** All records explicitly marked `EXPERIMENTAL / UNVALIDATED — SHADOW MODE`.
- [x] **Disabled by Default:** Default configuration flag verified as `ENABLE_SHADOW_ANOMALY_FUSION=0`.
- [x] **Empirical Performance Audited:** Sub-millisecond latency profile demonstrated and documented.

---
*End of Report.*


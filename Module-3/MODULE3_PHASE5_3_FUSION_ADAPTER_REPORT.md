# MODULE 3 — PHASE 5.3: KINEMATIC-TO-VIDEO FUSION ADAPTER AUDIT REPORT

**Date:** 2026-11-06  
**Module:** NEXORA Module 3 (Domain Fusion & Anomaly Detection)  
**Author:** AI Systems Engineering Team  
**Status:** COMPLETE & VERIFIED — READY FOR OPERATOR REVIEW  
**Scope Boundary:** Strictly isolated from live NATS production event bus and live Module 3 risk scoring. No modifications made to Module 2, Module 4, Module 5, or Module 6.

---

## EXECUTIVE SUMMARY

Phase 5.2 successfully established a bit-exact PyTorch and ONNX reproduction of the official Sultani et al. CVPR 2018 weakly supervised video anomaly detection model (`weights_L1L2.mat`, SHA-256: `4f694313...`). In Phase 5.3, we designed and implemented a modular, auditable, and mathematically conservative **Fusion Adapter** (`Module-3/src/anomaly_fusion.py`) bridging:

1. **CVPR 2018 Video-Level Anomaly Scores:** Spatiotemporally aggregated visual features (4096-dimensional C3D scene vectors across 16-frame segments).
2. **Module 2 ByteTrack Kinematic Trajectory Features:** Spatially-localized bounding-box kinematics ($vx, vy, ax, ay, \text{heading}, \text{dwell}$) tied to persistent entity track IDs.
3. **Module 3 Deterministic Domain Risk Indicators:** Rule-based spatial zone violations, loitering dwell limits, and perimeter breach indicators.

### Key Architectural Safeguards Implemented
- **No False Individual Attribution:** Global C3D video features lack bounding-box localization. When multiple objects are co-present in a scene, video anomalies are strictly classified as `CO_OCCURRING_UNLINKED` with explicit provenance disclaimers. Scene-level video context is never conflated with individual guilt.
- **Zero-Substitution Policy:** Missing or unproduced signals are **never** replaced with $0.0$ or default priors. Missing signals remain `None` and are explicitly flagged `is_available = False`. Fusion weights dynamically re-normalize across active signals.
- **Temporal Staleness Gating:** Cross-signal temporal drift exceeding $\Delta t_{\text{max}} = 5.0\text{s}$ triggers `is_stale = True`, excluding the stale signal from active fusion and logging an operator alert.
- **Neutral Output Labeling:** Model outputs are strictly labeled `FUSED ANOMALY RANKING SCORE` (never "crime probability" or "confirmed threat").
- **Human-in-the-Loop Mandate:** Every generated record enforces `human_review_required = True`.
- **Calibration Readiness Gate:** Probability calibration is blocked until at least 100 positive and 100 negative multi-modal paired samples from isolated video sources are verified. Outputs remain `UNCALIBRATED_RANKING_SCORE`.
- **100% Test Pass Rate:** 15/15 unit tests in `test_anomaly_fusion.py` passed; 80/80 Module 3 tests passed; 43/43 Module 2 tests passed.

---

## 1. ARCHITECTURE AND SIGNAL FLOW INSPECTION

To ensure complete modular decoupling, we audited each input signal's dimensionalities, temporal intervals, spatial localization, and operational semantics.

```mermaid
flowchart TD
    subgraph M1_M2["Module 1 & Module 2 (Perception & Kinematics)"]
        CamStream["Camera Stream (FOV)"] --> C3D["C3D Feature Extractor (16 frames)"]
        CamStream --> YOLO["YOLOv8 Object Detector"]
        YOLO --> ByteTrack["ByteTrack Association"]
        ByteTrack --> Kinematics["Kinematic Feature Extractor<br/>(vx, vy, ax, ay, dwell, history)"]
    end

    subgraph M3_AI["Module 3 AI & Rule Models (Isolated)"]
        C3D --> CVPR["CVPR 2018 MLP Model<br/>(4096 -> 512 -> 32 -> 1)"]
        Kinematics --> KinTCN["Kinematic Trajectory TCN<br/>(32 x 12 -> 1)"]
        ByteTrack --> GeoRules["Deterministic Geo/Zone Rules<br/>(Restricted Zone, Dwell)"]
    end

    subgraph Fusion["AnomalyFusionAdapter (anomaly_fusion.py)"]
        CVPR --> VidSig["Video Signal Provenance<br/>(Global Scene Context)"]
        KinTCN --> KinSig["Kinematic Signal Provenance<br/>(Track-Localized)"]
        GeoRules --> DetSig["Deterministic Risk Flags<br/>(Rule Violations)"]
        
        VidSig & KinSig & DetSig --> Guardrails["Guardrails & Boundaries:<br/>1. Multi-Object Spatial Check<br/>2. Temporal Drift Gating (|dt| <= 5s)<br/>3. Zero-Substitution Check<br/>4. Calibration Readiness Check"]
        
        Guardrails --> FusionLogic["Fusion Scoring Engine:<br/>- INDEPENDENT_VECTOR<br/>- MAX_EVIDENCE_RANKING<br/>- RULE_WEIGHTED_HEURISTIC"]
        
        FusionLogic --> Record["UnifiedAnomalyEvidence Record<br/>- Label: 'FUSED ANOMALY RANKING SCORE'<br/>- Calibration: UNCALIBRATED_RANKING_SCORE<br/>- Human Review Required: True<br/>- Audit Trace & Contributing Signals"]
    end

    Record --> OperatorReview["Module 4 / C2 Human Review Gate"]
```

### Signal Characteristic Comparison

| Dimension | CVPR 2018 Video Anomaly | ByteTrack Kinematic Anomaly | Deterministic Risk Rules |
| :--- | :--- | :--- | :--- |
| **Input Representation** | 4096-dim C3D vector (16-frame spatiotemporal volume) | 12-dim trajectory vector across 32-frame sliding window | Geospatial polygon containment & dwell thresholds |
| **Spatial Localization** | **None (Full Camera FOV)** | **High (Bounding box $[x, y, w, h]$, track ID)** | **High (OSM Zone polygon / GPS coordinates)** |
| **Temporal Granularity** | Segment-level ($16$ frames $\approx 0.53\text{s}$ at 30 FPS) | Frame-level ($30\text{Hz}$) with track duration tracking | Continuous observation interval |
| **Output Interpretation** | Uncalibrated anomaly ranking score $[0.0, 1.0]$ | Uncalibrated behavioral divergence score $[0.0, 1.0]$ | Deterministic rule penalty $[0.0, 1.0]$ |
| **Failure Modes** | Camera shake, lighting changes, background motion | Bounding box jitter, track fragmentation/swaps | Misconfigured zone polygons, GPS drift |
| **Model Checksum** | ONNX SHA-256: `53a1226c...` | ONNX SHA-256: `12a514ad...` | Deterministic logic (no neural weights) |

---

## 2. SPATIAL AND TEMPORAL ASSOCIATION GUARDRAILS

### 2.1 The Spatial Ambiguity Boundary
Weakly supervised surveillance models (such as Sultani et al. CVPR 2018) operate on video-level or clip-level visual features. Spatiotemporal 3D convolutions pool spatial dimensions $(H \times W)$ into a single 4096-dimensional scene embedding.

> [!WARNING]
> **False Attribution Risk:** When a fight, robbery, or fallen object occurs in an area where multiple individuals are present, the CVPR 2018 model indicates that *something anomalous is occurring in the frame*. It **cannot** specify which bounding box contains the anomaly.
> 
> Falsely assigning this score to `track_id = "person-01"` would generate false accusations against innocent bystanders.

The `AnomalyFusionAdapter` enforces three distinct association states:

```python
class AssociationType(str, Enum):
    VIDEO_LEVEL_SCENE = "VIDEO_LEVEL_SCENE"       # Video signal only; no individual track
    TRACK_LEVEL_KINEMATIC = "TRACK_LEVEL_KINEMATIC" # Kinematic signal only; localized trajectory
    CO_OCCURRING_UNLINKED = "CO_OCCURRING_UNLINKED" # Co-present signals without spatial linkage
```

#### Guardrail Logic:
1. **Multi-Object Scene ($N_{\text{tracks}} > 1$):**
   If a video anomaly coincides with multiple active entity tracks:
   - `association_type = AssociationType.CO_OCCURRING_UNLINKED`
   - `association_reason = "Video anomaly score represents whole-frame scene context across full camera FOV. Because N objects are present, video anomaly CANNOT be attributed to track [track_id]. Signals are treated as co-occurring without spatial linkage."`
2. **Single-Object Scene ($N_{\text{tracks}} = 1$):**
   Even when only one track is detected, C3D features aggregate environmental changes. The association is classified as `CO_OCCURRING_UNLINKED` with explicit disclosure:
   - `association_reason = "Single entity track [track_id] observed concurrently with scene anomaly. Video anomaly reflects whole-camera visual context; kinematic score reflects localized trajectory. C3D spatial localization is unverified."`
3. **Pure Video Event ($N_{\text{tracks}} = 0$):**
   - `association_type = AssociationType.VIDEO_LEVEL_SCENE`
   - `track_id = None`
4. **Pure Kinematic Event (No Video Score):**
   - `association_type = AssociationType.TRACK_LEVEL_KINEMATIC`

### 2.2 Temporal Alignment and Staleness Gating
Sensor clocks, model inference queues, and network hops can introduce latency. The adapter enforces a temporal alignment gate:
$$\Delta t = |t_{\text{reference}} - t_{\text{signal}}|$$
- If $\Delta t > 5.0\text{ seconds}$:
  - `signal_provenance.is_stale = True`
  - `signal_provenance.staleness_reason = f"Temporal drift {drift:.2f}s exceeds 5.0s threshold."`
  - The stale signal is **excluded from active weighted fusion**.
  - A warning is appended to `explainability.warnings`.

---

## 3. SIGNAL PROVENANCE & MISSING DATA POLICY

### 3.1 Strict Zero-Substitution Prevention
A common flaw in multi-modal systems is substituting `0.0` or neutral defaults for missing inputs. If a video model fails or a camera is temporarily disconnected:
- Replacing video anomaly with `0.0` artificially deflates the overall risk score, potentially masking an ongoing kinematic anomaly.
- Replacing missing signals with default priors introduces fabricated evidence.

**Implemented Policy:**
- When a signal is missing, `score = None` and `is_available = False`.
- In `RULE_WEIGHTED_HEURISTIC`, active weights are dynamically re-normalized over only available, non-stale signals:
$$w_i' = \frac{w_i}{\sum_{j \in \text{available}} w_j}$$
- If all signals are missing or stale, `fused_ranking_score = None` and `alert_tier = AlertTier.NOMINAL`.

### 3.2 Signal Provenance Schema

Each signal maintains a `SignalProvenance` record:
```json
{
  "model_name": "cvpr2018_c3d_mlp",
  "model_version": "cvpr2018-ucf-crime-official-v1",
  "source_id": "cam-south-01",
  "timestamp_iso": "2026-11-05T18:00:01.000Z",
  "epoch_timestamp": 1762365601.0,
  "model_hash_sha256": "sha256:53a1226c56f975b74b75e323898da4a5eb1ffb92ad9ddb53033b79855eb0b01f",
  "latency_ms": 0.52,
  "is_available": true,
  "is_stale": false,
  "staleness_reason": null,
  "metadata": {
    "peak_segment_index": 15,
    "mean_score": 0.3541
  }
}
```

---

## 4. FUSION POLICIES & EXPLAINABILITY TRACE

The `AnomalyFusionAdapter` supports three auditable fusion strategies:

### 4.1 Supported Fusion Methods

1. **`INDEPENDENT_VECTOR`:**
   - Retains each active signal separately without scalar compression.
   - `fused_ranking_score = None`.
   - Used when downstream consumers or specialized human interfaces inspect individual orthogonal modalities directly.
2. **`MAX_EVIDENCE_RANKING`:**
   - Conservatively identifies the maximum anomaly signal:
$$S_{\text{fused}} = \max_{i \in \text{available}} (S_i)$$
   - Allocates $1.0$ weight to the peak signal and $0.0$ to others.
3. **`RULE_WEIGHTED_HEURISTIC` (Default):**
   - Combines evidence using baseline weights:
     - Video Scene Anomaly ($w_{\text{vid}} = 0.35$)
     - Kinematic Trajectory Anomaly ($w_{\text{kin}} = 0.40$)
     - Deterministic Risk Rules ($w_{\text{det}} = 0.25$)
   - Dynamically re-normalized across available signals to maintain $\sum w_i' = 1.0$.

### 4.2 Standardized Alert Tiers

| Tier Name | Score Range | Operational Meaning | Action Required |
| :--- | :--- | :--- | :--- |
| **`NOMINAL`** | $s < 0.40$ or $s = \text{None}$ | Normal background behavior | Background logging |
| **`ELEVATED_ATTENTION`** | $0.40 \le s < 0.75$ | Behavioral divergence or single rule violation | Flagged in C2 timeline for situational awareness |
| **`HIGH_ANOMALY`** | $s \ge 0.75$ | Severe kinematic spike, high video anomaly, or perimeter breach | Module 4 operator review modal triggered |

### 4.3 Explainability Trace Example

```json
{
  "fusion_method": "RULE_WEIGHTED_HEURISTIC",
  "raw_signals": {
    "video_anomaly": 0.8245,
    "kinematic_anomaly": 0.74,
    "deterministic_risk": 0.40
  },
  "weights_applied": {
    "video_anomaly": 0.35,
    "kinematic_anomaly": 0.40,
    "deterministic_risk": 0.25
  },
  "contributing_signals": [
    "video_anomaly_score=0.82 (scene context)",
    "kinematic_anomaly_score=0.74 (track [track-42])",
    "deterministic_rules=[restricted_zone_entry] (score=0.40)"
  ],
  "summary": "Rule-weighted heuristic fusion yielded 0.68 using active signals: [video_anomaly: 0.82 (weight 0.35), kinematic_anomaly: 0.74 (weight 0.40), deterministic_risk: 0.40 (weight 0.25)].",
  "warnings": []
}
```

---

## 5. CALIBRATION READINESS AUDIT

### 5.1 Dataset Availability & Limitations
Our empirical dataset inspection identified:
- **Local UCF-Crime Sample Count:** Exactly 10 pre-extracted feature files exist in `Module-3/data/` (7 anomalous, 3 normal).
- **Modality Mismatch:** The 10 sample files contain only 4096-dim whole-frame C3D vectors. They contain **zero** synchronized bounding-box annotations or ByteTrack kinematic histories.
- **Sample Distribution:** All 10 files belong to the CVPR 2018 test split.

### 5.2 Mathematical Distortion of Sparse Calibration
Parametric calibration (such as Platt scaling / logistic calibration) fits:
$$P(Y = 1 \mid s) = \frac{1}{1 + \exp(A \cdot s + B)}$$
Isotonic regression fits a monotonic step function $\hat{y} = m(s)$.

When calibrated on $N < 100$ samples per class:
1. **Variance Explosion:** The Fisher Information matrix $I(A, B) = \sum p_i(1-p_i) x_i x_i^T$ is ill-conditioned, leading to huge standard errors on parameters $A$ and $B$.
2. **Tail Inaccuracy:** The sigmoid slopes diverge rapidly in extreme ranges ($s \approx 0.0$ or $s \approx 1.0$), outputting false confidence ($0.999$ or $0.001$).
3. **False Security:** An uncalibrated ranking score behaves predictably as an ordinal ranking metric, whereas an overfitted calibration creates the false illusion of a calibrated Bayesian probability.

### 5.3 Automated Calibration Readiness Guardrail
The function `check_calibration_readiness()` programmatically enforces:
1. **$N \ge 100$ per class:** Minimum 100 anomalous and 100 normal samples ($N_{\text{total}} \ge 200$).
2. **Multi-Modal Synchronization:** C3D video features must be time-synchronized with spatial bounding-box trajectories.
3. **Video-Level Isolation:** Dataset must be partitioned by source video ID to prevent temporal leakage.

Unless all three conditions are satisfied, calibration is blocked:
- `calibration_status = CalibrationStatus.UNCALIBRATED_RANKING_SCORE`
- Output label remains `FUSED ANOMALY RANKING SCORE`
- Any attempt to request calibrated probability emits an audit warning.

---

## 6. VERIFICATION AND TEST RESULTS

We created `Module-3/tests/test_anomaly_fusion.py` containing 15 comprehensive tests covering all edge cases and guardrails.

### Test Execution Log

```
============================= test session starts =============================
platform win32 -- Python 3.13.7, pytest-9.1.1, pluggy-1.6.0 -- E:\IBM project\.venv\Scripts\python.exe
rootdir: E:\IBM project\Module-3
configfile: pytest.ini
collected 15 items

Module-3\tests\test_anomaly_fusion.py::test_full_multimodal_fusion PASSED [  6%]
Module-3\tests\test_anomaly_fusion.py::test_missing_video_signal_no_zero_substitution PASSED [ 13%]
Module-3\tests\test_anomaly_fusion.py::test_missing_kinematic_signal_scene_context_only PASSED [ 20%]
Module-3\tests\test_anomaly_fusion.py::test_multi_object_spatial_ambiguity_guardrail PASSED [ 26%]
Module-3\tests\test_anomaly_fusion.py::test_temporal_drift_staleness_gating PASSED [ 33%]
Module-3\tests\test_anomaly_fusion.py::test_fusion_methods PASSED        [ 40%]
Module-3\tests\test_anomaly_fusion.py::test_alert_tiers PASSED           [ 46%]
Module-3\tests\test_anomaly_fusion.py::test_calibration_readiness_guardrail PASSED [ 53%]
Module-3\tests\test_anomaly_fusion.py::test_serialization_to_dict PASSED [ 60%]
Module-3\tests\test_anomaly_fusion.py::test_all_missing_signals PASSED   [ 66%]
Module-3\tests\test_anomaly_fusion.py::test_high_anomaly_tier_threshold PASSED [ 73%]
Module-3\tests\test_anomaly_fusion.py::test_kinematic_physical_spikes_heuristic PASSED [ 80%]
Module-3\tests\test_anomaly_fusion.py::test_future_timestamp_drift_rejection PASSED [ 86%]
Module-3\tests\test_anomaly_fusion.py::test_custom_weights_configuration PASSED [ 93%]
Module-3\tests\test_anomaly_fusion.py::test_deterministic_input_formats PASSED [100%]

============================= 15 passed in 2.32s ==============================
```

### Full System Regression Verification

1. **Module 3 Full Suite:**
   - 80/80 tests passing in 8.03 seconds.
   - Includes anomaly models, geolocalization, API endpoints, contracts, contradiction resolution, and fusion adapter.
2. **Module 2 Full Suite:**
   - 43/43 tests passing in 14.23 seconds.
   - Includes ByteTrack kinematics, database persistence, live consumer, and rules engine.
3. **Cross-Module Integrity:**
   - Zero breaking changes to shared contracts or schemas.
   - Zero modifications to Modules 2, 4, 5, or 6.

---

## 7. AUDIT SUMMARY & NEXT STEPS

| Dimension | Specification | Audit Result | Status |
| :--- | :--- | :--- | :--- |
| **Model Ingestion** | CVPR 2018 + ByteTrack Kinematics + Rules | Ingests `CVPRAnomalyPrediction`, `UnitEventPayload`, `dict` | **VERIFIED** |
| **Spatial Boundary** | No false attribution in multi-object scenes | `CO_OCCURRING_UNLINKED` guardrail enforced | **VERIFIED** |
| **Missing Data Policy** | No zero-substitution; dynamic re-weighting | Flags `is_available = False`, re-normalizes weights | **VERIFIED** |
| **Temporal Gating** | Reject signals with drift $> 5.0\text{s}$ | Stale signals flagged and excluded from active fusion | **VERIFIED** |
| **Labeling Policy** | Neutral ranking score, never "crime probability" | Strictly `FUSED ANOMALY RANKING SCORE` | **VERIFIED** |
| **Human Review Gate** | Human-in-the-loop mandatory | `human_review_required = True` on all records | **VERIFIED** |
| **Calibration Gate** | Block calibration on sparse data ($< 100$/class) | Automated check enforces $N \ge 100$ per class | **VERIFIED** |
| **Test Coverage** | Comprehensive unit & regression tests | 15/15 adapter tests; 80/80 Module 3; 43/43 Module 2 | **VERIFIED** |

### Recommendations for Subsequent Phases
1. **Module 4 Integration Gate:** Maintain the fusion adapter in isolated offline verification mode until Module 4 operators review and approve the multi-modal explainability trace schema.
2. **Multi-Modal Data Acquisition:** When expanding the training dataset, prioritize capturing synchronized video and tracking feeds to enable valid spatial attribution research and eventual probability calibration.
3. **No Automatic Live Bus Publishing:** Do not route fused anomaly scores to the live NATS bus without explicit operator configuration and approval.


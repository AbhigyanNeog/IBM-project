# NEXORA Module 3 — Phase 4 Real Dataset Readiness & AI Integration Report

**Document ID:** `NEXORA-M3-PHASE4-READINESS-2026-11`  
**Classification:** AI Architecture & Operational Integration Readiness  
**Target Module:** Module 3 (Domain Fusion & Temporal Anomaly Detection)  
**Status:** Prepared & Validated (Pre-Integration Gate)  
**Date:** 2026-11-05  

---

## 1. Executive Summary

Following the independent Phase 3 technical audit, this Phase 4 preparation effort establishes the architectural, procedural, and safety foundations required **BEFORE** any AI anomaly detection scores are introduced into NEXORA Module 3's live Bayesian risk scoring or Module 4 approval workflows.

### Key Audit Conclusions & Prepared Foundations

```
                    ┌────────────────────────────────────────────────────────┐
                    │               MODULE 2 UNIT AI (EDGE)                  │
                    │   YOLOv8n Detections + ByteTrack Kinematics            │
                    │   - 12D Vector: [cx, cy, w, h, vx, vy, ax, ay, θ]      │
                    │   - Real Tracks: 193 in SQLite (12 with live vx/ax)    │
                    └───────────────────────────┬────────────────────────────┘
                                                │ NATS `hev.v1.unit.event`
                                                ▼
                    ┌────────────────────────────────────────────────────────┐
                    │            MODULE 3 TEMPORAL AI PIPELINE               │
                    │                                                        │
                    │  ┌──────────────────────────────────────────────────┐  │
                    │  │ KinematicFeatureAdapter (Resilient Multi-Format) │  │
                    │  └────────────────────────┬─────────────────────────┘  │
                    │                           ▼                            │
                    │  ┌──────────────────────────────────────────────────┐  │
                    │  │ KinematicTrajectoryTCN (< 0.2ms CPU Latency)     │  │
                    │  └────────────────────────┬─────────────────────────┘  │
                    │                           │ Raw Anomaly Score          │
                    │                           ▼                            │
                    │  ┌──────────────────────────────────────────────────┐  │
                    │  │ Temporal False-Positive Hysteresis Filter        │  │
                    │  │ - Duration Gate: >= 2.0s                          │  │
                    │  │ - Consecutive Gate: >= 3 windows                 │  │
                    │  │ - Coasting Grace: <= 1.5s                        │  │
                    │  │ - Stationary Inhibitor                           │  │
                    │  └────────────────────────┬─────────────────────────┘  │
                    │                           │ Gated Decision             │
                    │                           ▼                            │
                    │  ┌──────────────────────────────────────────────────┐  │
                    │  │ Score Calibration & Tiering                      │  │
                    │  │ - Uncalibrated Guardrail -> 'ANOMALY SCORE'      │  │
                    │  │ - Operational Alert Tiers (Nominal/Elevated/High)│  │
                    │  └────────────────────────┬─────────────────────────┘  │
                    │                           ▼                            │
                    │  ┌──────────────────────────────────────────────────┐  │
                    │  │ AnomalyEvidenceRecord                            │  │
                    │  │ - Identity, Signals, Checksums, Disclaimer       │  │
                    │  └────────────────────────┬─────────────────────────┘  │
                    └───────────────────────────┼────────────────────────────┘
                                                │ (Decoupled until Phase 5)
                                                ▼
                    ┌────────────────────────────────────────────────────────┐
                    │          PRODUCTION LIVE RISK SCORER (M3)              │
                    │          - Pure Bayesian Domain Fusion (Untouched)     │
                    │          - Module 4 Approval Logic (Untouched)         │
                    └───────────────────────────┘
```

1. **Dataset Reality:** Zero real UCF-Crime video files or pre-extracted `.npy` feature files exist on disk. A dry-run readiness check (`audit_dataset_readiness()`) was deployed and strictly enforces a hard stop if real video training is attempted without real files.
2. **Video-Level Split & Anti-Leakage:** Implemented [`RealVideoFeatureDataset`](file:///Module-3/src/real_datasets.py#L48-L125) enforcing video-level partitioning (70% train / 15% val / 15% test). Segments from the same video are never split across train and test sets.
3. **Module 2 Kinematic Audit:** Audited `Module 2/data/unit_ai.db` (17.4 MB, 6,231 events, 193 tracks). Verified 1,233 live events and 12 multi-point tracks with active `vx, vy, ax, ay` kinematics.
4. **Resilient Feature Extraction:** Enhanced [`KinematicFeatureAdapter`](file:///Module-3/src/kinematic_adapter.py#L153-L215) to ingest envelope-wrapped events, top-level payloads, and attributes seamlessly.
5. **Score Calibration Guardrails:** Authored [`calibration.py`](file:///Module-3/src/calibration.py) providing Platt (logistic) and Isotonic calibration with a strict code guardrail refusing to fit calibrators on synthetic data. Until fitted on real held-out validation data, all model outputs are explicitly labeled **`ANOMALY SCORE`**, never `PROBABILITY`.
6. **Temporal False-Positive Gating:** Engineered [`TemporalAnomalyFilter`](file:///Module-3/src/temporal_gating.py#L65-L210) enforcing minimum track duration ($\ge 2.0\text{s}$), consecutive anomaly confirmation ($\ge 3$ windows), stationary motion suppression, and coasting grace ($\le 1.5\text{s}$).
7. **Audit-Grade Evidence Packaging:** Created [`anomaly_evidence.py`](file:///Module-3/src/anomaly_evidence.py) emitting structured [`AnomalyEvidenceRecord`](file:///Module-3/src/anomaly_evidence.py#L22-L82) with contributing signals, timestamps, SHA-256 hashes, and non-accusatory disclaimers.
8. **Decoupling Maintained:** Module 3 live Bayesian risk scoring, Module 4 approval logic, and NATS topics remain **100% untouched**. All 54 Module 3 tests and 43 Module 2 tests passed with zero regressions.

---

## 2. Actual Datasets Available vs Missing

### 2.1 Local Storage Audit

An automated scan of the local filesystem confirmed the exact data footprint:

| Storage Location | File / Directory | Size | Status | Description |
| :--- | :--- | :---: | :---: | :--- |
| `Module-3/data/ucf_crime/` | `dataset_metadata.json` | 1,119 B | `PRESENT` | Formal schema & CRCV license documentation. |
| `Module-3/data/ucf_crime/features/` | `*.npy` | 0 B | `MISSING` | Pre-extracted I3D (1024-dim) or C3D (4096-dim) video features. |
| `Module-3/data/` | `camera_calibration.json` | 3,217 B | `PRESENT` | Camera extrinsics/intrinsics for georeferencing. |
| `Module 2/data/` | `unit_ai.db` | 17.4 MB | `PRESENT` | SQLite database: 6,231 UnitEvents, 193 tracks (12 with live kinematics). |
| `Module 2/data/unit_events/` | `cam-tabletop-photo.jsonl` | 170 KB | `PRESENT` | Static tabletop replay fixture (pre-Phase 1, null velocity). |
| `Module 1/data/replay/` | `sample_video1.mp4`, `sample_video2.mp4` | ~12 MB | `PRESENT` | Synthetic/demo MP4 surveillance video clips. |

### 2.2 Missing Datasets & Download Blockers

1. **UCF-Crime Pre-Extracted Features (`features/*.npy`):**
   - **Required Volume:** ~2.8 GB for I3D features across 1,900 surveillance videos, or ~110 GB for raw untrimmed MP4 videos.
   - **Download Blocker:** Downloading multi-gigabyte external research datasets requires external network connectivity, disk allocation, and acceptance of the CRCV University of Central Florida non-commercial license.
   - **Action Taken:** Authored [`prepare_ucf_crime.py`](file:///Module-3/scripts/prepare_ucf_crime.py) and added `--check-readiness` to [`train_anomaly_detector.py`](file:///Module-3/scripts/train_anomaly_detector.py). The training pipeline will not fabricate synthetic data when `--dataset-mode real_video` is requested; it halts with an explicit error detailing the missing path.

2. **Ground-Truth Real Kinematic Anomaly Labels:**
   - The 193 real tracks in `Module 2/data/unit_ai.db` represent nominal laboratory and camera test recordings. They do not yet have human-annotated ground-truth anomaly binary tags ($Y \in \{0, 1\}$).
   - Training a weakly supervised model on real kinematics requires either:
     - Real tracking logs collected while anomalous scenarios (running, loitering, intrusion) are staged.
     - Extracted bounding boxes from labeled surveillance benchmarks (e.g., MOT17, VisDrone, or UCF-Crime object detections).

---

## 3. Data Leakage & Validation Risks

### 3.1 The Danger of Frame-Level / Segment-Level Random Splitting
In surveillance video anomaly detection, randomly shuffling 32-segment bags across train and test sets creates severe **temporal leakage**:
* Adjacent temporal segments from the same 5-minute video share the same background, lighting, camera position, and actors.
* Models trained on randomly shuffled segments achieve artificially inflated benchmark scores ($> 95\%$ ROC-AUC) because they memorize camera backgrounds rather than learning anomalous dynamics.

### 3.2 Implemented Countermeasures: Strict Video-Level Splitting
In [`RealVideoFeatureDataset`](file:///Module-3/src/real_datasets.py#L48-L125), we implemented video-level partitioning:
1. Strips segment suffixes from feature filenames to isolate the base video identifier:
   $$\text{'Burglary001\_x264\_segment\_01.npy'} \implies \text{'Burglary001\_x264'}$$
2. Randomly shuffles the unique video identifiers using a fixed seed (`seed=42`).
3. Allocates 70% of unique videos to `train`, 15% to `val`, and 15% to `test`.
4. Ensures that **all segments and bags from a given video exist exclusively in one split**.

---

## 4. Real-Data Training Pipeline Architecture

The training pipeline in [`Module-3/scripts/train_anomaly_detector.py`](file:///Module-3/scripts/train_anomaly_detector.py) was enhanced to support three explicit operational modes:

```powershell
# 1. Inspect local dataset readiness and provenance
python scripts/train_anomaly_detector.py --check-readiness

# 2. Train on real UCF-Crime I3D video features (Strict video-level split)
python scripts/train_anomaly_detector.py --dataset-mode real_video --features-dir data/ucf_crime/features --epochs 20

# 3. Train on real Module 2 SQLite tracking trajectories
python scripts/train_anomaly_detector.py --dataset-mode real_kinematics --db-path "../Module 2/data/unit_ai.db"

# 4. Run reproducible synthetic CI/unit-test benchmark (Default)
python scripts/train_anomaly_detector.py --dataset-mode synthetic --seed 42
```

### Readiness Verification Output
Running `--check-readiness` outputs an audit log:
```json
{
  "ucf_crime_video_features": {
    "path": "E:\\IBM project\\Module-3\\data\\ucf_crime\\features",
    "is_present": false,
    "feature_files_count": 0,
    "status": "MISSING_DOWNLOAD_REQUIRED",
    "blocker": "Pre-extracted I3D features (~2.8GB) must be downloaded from CRCV or RTFM mirror."
  },
  "module2_kinematic_tracks": {
    "path": "E:\\IBM project\\Module 2\\data\\unit_ai.db",
    "is_present": true,
    "total_tracks": 193,
    "tracks_with_kinematics": 12,
    "status": "READY_FOR_CALIBRATION"
  },
  "overall_readiness": "DATASET_INCOMPLETE_TRAINING_BLOCKED"
}
```

---

## 5. Comprehensive Evaluation Framework

Implemented [`Module-3/src/evaluation.py`](file:///Module-3/src/evaluation.py) providing audit-grade statistical evaluation across multiple operational dimensions:

### 5.1 Metrics Computed
1. **Area Under Curves:** ROC-AUC and PR-AUC.
2. **Threshold Sweep:** Precision, Recall, F1, and False-Positive Rate across $th \in [0.10, 0.90]$.
3. **Operational Operating Points:** FPR at 90% Recall and FPR at 95% Recall.
4. **Confusion Matrix:** True Positives (TP), False Positives (FP), True Negatives (TN), False Negatives (FN).
5. **System Performance:** CPU execution latency (mean, p95, p99) and peak memory usage via `tracemalloc`.

### 5.2 Mandatory Provenance Tagging
To prevent reporting synthetic results as real-world benchmarks, [`evaluate_anomaly_predictions`](file:///Module-3/src/evaluation.py#L38-L125) requires an explicit `dataset_type` argument:
- `SYNTHETIC_UNIT_TEST`: Emits explicit caution banner stating metrics do not represent surveillance accuracy.
- `REAL_DATA_VALIDATION`: Real validation split.
- `REAL_DATA_HELD_OUT_TEST`: Real held-out evaluation.

---

## 6. Module 2 Kinematic Feature Validation

### 6.1 Real Database Inspection
Inspected `Module 2/data/unit_ai.db` (SQLite, 17.4 MB):
- **Total UnitEvents:** 6,231 records.
- **Events with populated `velocity`:** 1,233 records.
- **Events with `velocity IS NULL`:** 4,998 records (legacy static tabletop demo replays prior to Phase 1).
- **Tracks with full `vx, vy, ax, ay` history:** 12 tracks recorded during Phase 1 validation.

### 6.2 Unit Consistency & Temporal Accuracy
- **Timestamps:** ISO-8601 UTC strings (`2026-11-04T18:13:34.404Z`) and numeric unix epoch floats.
- **Coordinates:** Normalized $[0.0, 1.0]$ relative to camera resolution.
- **Velocity:** Normalized units per second ($v / \Delta t$), where $\Delta t$ is computed from actual epoch deltas.
- **Acceleration:** Numerical derivative of velocity ($\Delta v / \Delta t$) clamped to $[-1.0, 1.0]$.
- **Heading:** Degrees $[0^\circ, 360^\circ]$ mapped to $[\sin\theta, \cos\theta]$ in the adapter.

### 6.3 Perspective Scaling Vulnerability
* **Physical Reality:** Normalized image velocity depends heavily on distance from the camera.
  - A pedestrian walking at 1.2 m/s right in front of a wide-angle camera can traverse 50% of the screen in 1.5s ($\text{speed} \approx 0.33$).
  - The same pedestrian 30 meters away will traverse $< 2\%$ of the screen in 1.5s ($\text{speed} \approx 0.01$).
* **Mitigation:**
  - Raw pixel-space kinematic scores must **never** be interpreted in isolation without photogrammetric distance normalization (Phase 2 georeferencing).
  - The temporal filter suppresses instantaneous spikes, requiring sustained anomalous velocity across at least 2.0 seconds.

---

## 7. Calibration Design & Alert Tiers

Authored [`Module-3/src/calibration.py`](file:///Module-3/src/calibration.py) providing:

### 7.1 Calibration Strategies
1. **Platt (Sigmoid) Calibration:**
   $$P(Y=1 \mid s) = \frac{1}{1 + \exp(-(A s + B))}$$
   Fits scalar parameters $A$ and $B$ via logistic regression on real validation logits.
2. **Isotonic Calibration:**
   Fits a non-parametric monotonic step function. Suitable once $> 100$ real validation events are collected.
3. **Threshold Alert Tiers:**
   - **`NOMINAL`:** $s < 0.40$ (Normal routine movement)
   - **`ELEVATED_ATTENTION`:** $0.40 \le s < 0.75$ (Atypical acceleration or directional shift)
   - **`HIGH_ANOMALY`:** $s \ge 0.75$ (Sustained erratic evasive burst or extreme loitering)

### 7.2 Safety Policy & Guardrails
- **Refusal to Fit on Synthetic Data:** [`PlattCalibrator.fit()`](file:///Module-3/src/calibration.py#L90-L115) and [`IsotonicCalibrator.fit()`](file:///Module-3/src/calibration.py#L145-L165) explicitly inspect dataset provenance. If `"synthetic"` is present, the calibrator refuses to fit, preventing overconfident probabilities.
- **Labeling Standard:** Until fitted on real held-out validation data, outputs are tagged `output_type="ANOMALY_SCORE"` and **must not** be displayed as probabilities.

---

## 8. Temporal False-Positive Gating Filter

Authored [`Module-3/src/temporal_gating.py`](file:///Module-3/src/temporal_gating.py) to resolve transient tracker jitter and ID recoveries:

| Gating Rule | Default Parameter | Operational Purpose |
| :--- | :---: | :--- |
| **Minimum Track Duration** | $T_{\text{min}} = 2.0\text{s}$ | Suppresses new ID spawn jitter and 1-frame false alarms. |
| **Consecutive Anomaly Windows** | $K = 3\text{ windows}$ | Requires anomaly score to persist across multiple consecutive updates. |
| **Coasting & Occlusion Grace** | $T_{\text{coast}} = 1.5\text{s}$ | Preserves consecutive counter across brief ByteTrack occlusions. |
| **Stationary Motion Inhibitor** | `is_stationary = True` | Stationary objects with zero velocity are inhibited from movement alerts. |
| **Multi-Camera Isolation** | Per `source_id` dict | States never leak across distinct camera streams. |

---

## 9. Safety & Evidence Traceability Record

Authored [`Module-3/src/anomaly_evidence.py`](file:///Module-3/src/anomaly_evidence.py). Every anomaly observation emitted by the pipeline produces an audit-grade [`AnomalyEvidenceRecord`](file:///Module-3/src/anomaly_evidence.py#L22-L82):

```json
{
  "evidence_id": "EV-ANOM-phone-cam-01-phone-cam-01-r1-0001-1730764800",
  "source_id": "phone-cam-01",
  "track_id": "phone-cam-01-r1-0001",
  "class_name": "person",
  "timestamp_iso": "2026-11-05T00:00:00Z",
  "track_duration_seconds": 3.5,
  "consecutive_anomalous_windows": 4,
  "is_gated_confirmed": true,
  "gating_status": "CONFIRMED",
  "raw_anomaly_score": 0.88,
  "output_label": "ANOMALY_SCORE",
  "alert_tier": "HIGH_ANOMALY",
  "model_version": "v1.0.0-phase3",
  "model_hash_sha256": "12A514AD1473662DCECFB5074C3E8FDBD16C4082124B0F2652A2C1DCB3E8F8AF",
  "contributing_signals": [
    "high_velocity_burst (speed=0.85 norm_units/s)",
    "rapid_acceleration_spike (accel=2.50 norm_units/s2)",
    "high_tcn_temporal_burst (peak_segment=25)"
  ],
  "explanation": "Observed behavioral divergence on person [phone-cam-01-r1-0001] via high_velocity_burst, rapid_acceleration_spike.",
  "disclaimer": "AI-detected behavioral movement anomaly. Requires operator verification. Not a confirmed crime or threat."
}
```

---

## 10. Test Suite Status & Verification Evidence

All test suites were executed with zero regressions:

1. **Module 3 Full Test Suite ([`Module-3/tests`](file:///Module-3/tests)):**
   - **54/54 tests passed (100%)** in 7.01s.
   - Includes 7/7 new tests in [`test_phase4_preparation.py`](file:///Module-3/tests/test_phase4_preparation.py):
     - `test_alert_tier_classification`: PASSED
     - `test_calibrators_refuse_synthetic_data`: PASSED
     - `test_temporal_gating_duration_and_consecutive_suppression`: PASSED
     - `test_stationary_object_suppression`: PASSED
     - `test_evidence_record_disclaimer_and_signals`: PASSED
     - `test_audit_identifies_missing_ucf_features`: PASSED
     - `test_extract_from_envelope_and_top_level_history`: PASSED

2. **Module 2 Full Test Suite ([`Module 2/tests`](file:///Module%202/tests)):**
   - **43/43 tests passed (100%)** in 14.88s.
   - Zero regressions across YOLOv8n, ByteTrack, and kinematics.

---

## 11. Next Steps & Exact Commands

When authorized to proceed with dataset acquisition or Phase 5 live fusion:

### Option A: Check Dataset Readiness
```powershell
cd "Module-3"
..\.venv\Scripts\python scripts/train_anomaly_detector.py --check-readiness
```

### Option B: Acquire UCF-Crime I3D Features (External Network Required)
```powershell
cd "Module-3"
# Run preparation utility to download CRCV / RTFM pre-extracted I3D features
..\.venv\Scripts\python scripts/prepare_ucf_crime.py --dir data/ucf_crime
```

### Option C: Execute Video-Level Real Training (Once Features are Present)
```powershell
cd "Module-3"
..\.venv\Scripts\python scripts/train_anomaly_detector.py --dataset-mode real_video --features-dir data/ucf_crime/features --epochs 20 --seed 42
```

### Option D: Proceed to Phase 5 Fusion
Integrate [`TemporalAnomalyFilter`](file:///Module-3/src/temporal_gating.py) and [`ThresholdAlertTier`](file:///Module-3/src/calibration.py) into Module 3's `RiskScorer` as an evidence input, ensuring raw scores are gated and strictly labeled as `ANOMALY SCORE`.


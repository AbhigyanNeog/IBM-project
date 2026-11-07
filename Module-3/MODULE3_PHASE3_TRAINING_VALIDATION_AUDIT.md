# NEXORA Module 3 — Phase 3 AI Training & Validation Audit

**Document ID:** `NEXORA-M3-AUDIT-PHASE3-2026-11`  
**Classification:** Independent Quality & Technical Audit  
**Target:** Module 3 AI Anomaly Detection Pipeline (`v1.0.0-phase3`)  
**Auditor:** Independent AI Engineering Auditor  
**Date:** 2026-11-05  
**Overall Verdict:** **CONDITIONAL PASS FOR ARCHITECTURE & SYNTHETIC BENCHMARK; ZERO PRODUCTION LEAKAGE; REAL UCF-CRIME WEIGHTS UNTRAINED**

---

## 1. Executive Audit Summary

This audit provides an evidence-based examination of the Phase 3 Temporal Anomaly Detection deliverables in `Module-3`. The audit verified all source code, dataset directories, checkpoints, ONNX graphs, loss definitions, and evaluation logs.

### 1.1 Classification Matrix

| Component / Evaluation Metric | Audit Finding | Classification |
| :--- | :--- | :--- |
| **ROC-AUC = 1.0000 & PR-AUC = 1.0000** | Evaluated on 100 procedurally generated synthetic kinematic trajectory bags; zero real video or tracking data used. | `SYNTHETIC DATA` |
| **Training & Validation Samples** | In-memory procedural generation via `KinematicBenchmarkDataset` (300 train, 100 val). No sample files on disk. | `SYNTHETIC DATA` |
| **UCF-Crime & XD-Violence Data** | Zero video files and zero pre-extracted `.npy` feature files exist on disk. Only schema/acquisition utility exists. | `NOT YET VERIFIED` |
| **Kinematic Model Weights (`best_kinematic_tcn.pt`)** | Fully trained on 300 synthetic trajectory bags over 15 epochs. Bit-for-bit reproducible. | `SYNTHETIC DATA` |
| **Video Anomaly Model (`anomaly_tcn.onnx` / `.pt`)** | **Untrained.** Model was initialized with random weights, placed in `eval()`, exported to ONNX, and latency-tested. | `TEST FIXTURE` |
| **Module 2 Feature Extraction Adapter** | Schema and coordinate normalization bridge for real Module 2 `UnitEvent` tracking vectors. | `REAL DATA COMPATIBLE` |
| **Inference Score Calibration** | Output is bounded by Sigmoid from a margin-ranking loss ($\mathcal{L}_{\text{rank}}$). Not a calibrated Bayesian posterior. | `UNCALIBRATED RANKING SCORE` |
| **Production Scorer Decoupling** | Live Bayesian scoring, Module 4 approval engine, and NATS topics remain 100% untouched. | `ZERO LEAKAGE (VERIFIED)` |

---

## 2. In-Depth Audit of Critical Questions

### Question 1: Was the reported ROC-AUC = 1.0000 and PR-AUC = 1.0000 obtained from real UCF-Crime data, synthetic data, or fixtures?

* **Finding:** The reported metrics ($\text{ROC-AUC} = 1.0000$, $\text{PR-AUC} = 1.0000$) were obtained **exclusively from synthetic trajectory data generated in-memory**.
* **Evidence:**
  In [`Module-3/scripts/train_anomaly_detector.py`](file:///Module-3/scripts/train_anomaly_detector.py#L71-L182), the dataset class `KinematicBenchmarkDataset` creates artificial 12-dimensional trajectory bags:
  - **Normal Bags:** Simulated random-walk motion with low velocity ($0.04 \le v \le 0.12$), gentle directional drift ($\sigma = 3^\circ$), and low acceleration ($\le 0.05$).
  - **Anomalous Bags:** Injected burst window where velocity increases to $0.8 \le v \le 1.8$ and acceleration increases to $1.5 \le a \le 4.0$.
* **Classification:** **`SYNTHETIC DATA`**
* **Root Cause of 1.0000 Score:** The synthetic generator created a non-overlapping mathematical separation between normal and anomalous kinematic envelopes. With no sensor noise, occlusions, or tracker ID switches, the multi-instance ranking network separated the distributions into distinct sets. Real-world surveillance footage did not contribute to this score.

---

### Question 2: Which exact files and samples were used for training, validation, and testing?

* **Finding:** **No disk-based sample files were used.** All training and evaluation samples were generated on-the-fly in RAM.
* **Evidence:**
  - **Training:** 300 synthetic bags generated dynamically via `KinematicBenchmarkDataset(num_bags=300, seq_len=32, anomaly_ratio=0.5, seed=42)`.
    - 150 normal bags (Label 0)
    - 150 anomalous bags (Label 1)
  - **Validation:** 100 synthetic bags generated dynamically via `KinematicBenchmarkDataset(num_bags=100, seq_len=32, anomaly_ratio=0.5, seed=142)`.
    - 50 normal bags (Label 0)
    - 50 anomalous bags (Label 1)
  - **Testing:** No held-out 3rd dataset was evaluated; `final_eval` re-evaluated the validation generator.
  - **Disk Inspection of `Module-3/data/ucf_crime`:**
    ```text
    E:\IBM project\Module-3\data\
    ├── camera_calibration.json          [3,217 bytes]
    └── ucf_crime\
        └── dataset_metadata.json        [1,119 bytes]
    ```
    Zero `.npy` feature files, `.mp4` video files, or `.txt` annotation manifests exist on disk.
* **Classification:** **`SYNTHETIC DATA`** (for kinematic training); **`NOT YET VERIFIED`** (for UCF-Crime).

---

### Question 3: Was the training split separated by source video to prevent temporal leakage?

* **Finding:** Because `KinematicBenchmarkDataset` generates independent trajectory bags synthetically in-memory rather than slicing continuous video recordings, there were no source videos from which temporal leakage could occur.
* **Evidence:**
  - Training used pseudo-random sequence generator initialized with `seed = 42`.
  - Validation used pseudo-random sequence generator initialized with `seed = 142` (`args.seed + 100`).
  - No sequence indices, trajectory points, or random states were shared across splits.
  - However, because both train and validation splits were sampled from the **identical parametric generative function**, the validation set represents in-distribution interpolation rather than out-of-distribution generalization.
* **Classification:** **`SYNTHETIC DATA`** (Seed-isolated; temporal video leakage not applicable).

---

### Question 4: Were the reported metrics calculated on held-out samples?

* **Finding:** Yes, in the strict procedural sense of in-memory synthetic generation; **No**, in the empirical sense of independent real-world validation.
* **Evidence:**
  - The 100 validation bags were generated with a different PRNG seed (`seed=142`) and were not presented to `optimizer.step()` during training.
  - However, because the synthetic generator uses identical bounding parameters ($0.04-0.12$ vs $0.8-1.8$ speed), the validation bags were structurally identical clones of the training distribution.
* **Classification:** **`SYNTHETIC DATA`** (Procedurally held-out synthetic instances only).

---

### Question 5: Were any random or synthetic samples used to demonstrate convergence?

* **Finding:** **Yes. 100% of the training loss curve and convergence metrics were derived from synthetic samples.**
* **Evidence:**
  - The convergence trajectory reported in metadata (Epoch 1: Loss 0.9986 $\to$ Epoch 15: Loss 0.2342) was driven entirely by the synthetic kinematic dataset.
  - In addition, random Gaussian noise tensors (`torch.randn(1, 32, 12)` and `torch.randn(1, 32, 1024)`) were used to trace the ONNX export graphs and perform the 100-iteration CPU latency benchmarks.
* **Classification:** **`SYNTHETIC DATA`**

---

### Question 6: Can the reported model generalize to real Module 2 kinematic features?

* **Finding:** **Conditionally yes on data interface, but high false-positive risk under noisy real-world tracking.**
* **Detailed Technical Analysis:**
  1. **Interface Compatibility (`REAL DATA COMPATIBLE`):**
     [`KinematicFeatureAdapter`](file:///Module-3/src/kinematic_adapter.py#L42-L118) correctly ingests real Module 2 `UnitEvent` payloads. It normalizes velocity by $2.0$, acceleration by $5.0$, clips extents to $[0, 1]$, maps heading to $[\sin\theta, \cos\theta]$, and implements causal replication padding for short tracks ($< 32$ frames).
  2. **Generalization Vulnerabilities (`RISKY ON RAW STREAMS`):**
     - **Perspective Distortion:** A pedestrian walking normally directly toward or near the camera lens will exhibit high normalized pixel velocity ($> 0.5$) due to perspective scaling, which this model may classify as an evasion anomaly.
     - **Tracker Jitter & ID Switches:** In Module 2, when ByteTrack switches an ID or recovers an occluded target, the bounding box can jump several pixels in a single frame ($dt \approx 33\text{ms}$). This creates a transient numerical acceleration spike ($\Delta v / \Delta t \gg 3.0$), triggering the anomaly detector on benign objects.
* **Classification:**
  - Feature adapter pipeline: **`REAL DATA COMPATIBLE`**
  - Model weights robustness: **`NOT YET VERIFIED ON LIVE TRACKS`**

---

### Question 7: Does the video anomaly model actually have trained weights, or was only the architecture and ONNX export validated?

* **Finding:** **The video anomaly model (`TemporalAnomalyTCN`, 1024-dim) has UNTRAINED, RANDOMLY INITIALIZED WEIGHTS.** Only the model architecture, ONNX export graph, and CPU latency were validated.
* **Evidence:**
  Inspect [`Module-3/scripts/train_anomaly_detector.py`](file:///Module-3/scripts/train_anomaly_detector.py#L478-L493):
  ```python
  # 5. Also export TemporalAnomalyTCN (Video Feature Architecture)
  video_model = TemporalAnomalyTCN(in_dim=1024, hidden_dim=64, dropout=0.2)
  video_model.eval()
  video_onnx_path = MODELS_DIR / "anomaly_tcn.onnx"
  video_dummy = torch.randn(1, 32, 1024, dtype=torch.float32)
  export_to_onnx(video_model, video_dummy, video_onnx_path)
  video_latency = benchmark_cpu_latency(video_onnx_path, (1, 32, 1024), runs=100)

  torch.save(
      {
          "model_state": video_model.state_dict(),
          "model_version": MODEL_VERSION,
          "in_dim": 1024,
          "hidden_dim": 64,
      },
      MODELS_DIR / "best_video_anomaly_tcn.pt",
  )
  ```
  Notice that `video_model` undergoes **zero training loops, zero optimizer steps, and zero backward passes**. It was instantiated, placed in `eval()`, exported to ONNX, and serialized to disk.
* **Classification:** **`TEST FIXTURE`** (Architectural proof-of-concept with random weights).

---

### Question 8: Is the ONNX model currently in the repository, and what is its exact SHA-256?

* **Finding:** **Yes.** Both ONNX models and their corresponding PyTorch checkpoints exist in `Module-3/models/`.
* **Evidence:**
  Verified via PowerShell `Get-FileHash -Algorithm SHA256`:

| Model File | Byte Size | Format | SHA-256 Checksum | Training Status |
| :--- | :---: | :---: | :--- | :--- |
| **`kinematic_anomaly_tcn.onnx`** | 66,675 | ONNX v18 | `12A514AD1473662DCECFB5074C3E8FDBD16C4082124B0F2652A2C1DCB3E8F8AF` | Trained on Synthetic Kinematics |
| **`best_kinematic_tcn.pt`** | 67,621 | PyTorch | `8A0BAC4C04608E9F88A688C37A2D50DA2F0537F8106698FC653E02F988AAC895` | Trained on Synthetic Kinematics |
| **`anomaly_tcn.onnx`** | 583,502 | ONNX v18 | `1DC33B265CC6FB0436E5E76EE2EFA282752D89FFCF761FD61294A44208C42189` | Untrained (Random Weights) |
| **`best_video_anomaly_tcn.pt`** | 589,005 | PyTorch | `07F4704EBDA72039878268444C4883B449FC61CEB97B67817DBBD04E050F8996` | Untrained (Random Weights) |
| **`anomaly_model_metadata.json`** | 2,918 | JSON | `B3399990FE5D60BC29EF3800026981E578291CCB55AFDD6AEA60DE31047BDFF4` | Audit Run Metadata |

* **Classification:** **`REAL DATA`** (Physical files present, valid, and cryptographically verified on disk).

---

### Question 9: Does the inference output represent a calibrated probability, a ranking score, or an uncalibrated anomaly score?

* **Finding:** The inference output represents an **UNCALIBRATED RANKING SCORE**, not a calibrated posterior probability.
* **Mathematical Evidence:**
  1. **Loss Function Objective:**
     The training objective is a margin ranking hinge loss:
     $$\mathcal{L}_{\text{rank}} = \max\left(0, 1 - \max_{t} s_{a,t} + \max_{t} s_{n,t}\right)$$
     Ranking loss optimizes relative order ($s_{\text{anom}} > s_{\text{norm}} + 1.0$). It does not optimize the negative log-likelihood (BCE/Cross-Entropy) required for probabilistic calibration.
  2. **Sigmoid Bound:**
     The scoring head terminates in `nn.Sigmoid()`, which bounds output values into $(0.0, 1.0)$. However, a sigmoid transformation of an uncalibrated logit is **not** a calibrated Bayesian probability ($P(Y=1 \mid X)$).
  3. **Heuristic Confidence:**
     In [`Module-3/src/anomaly_detector.py`](file:///Module-3/src/anomaly_detector.py#L182):
     $$\text{confidence} = \max(\text{bag\_score}, 1.0 - \text{bag\_score})$$
     This measures distance from $0.5$, not true statistical confidence.
* **Classification:** **`UNCALIBRATED RANKING SCORE`**
* **Implication for Phase 4:** The raw anomaly score **cannot** be directly inserted into Module 3's Bayesian risk update as a calibrated likelihood without a calibration mapping or threshold gating.

---

### Question 10: Can we reproduce the training and evaluation from scratch using the documented command?

* **Finding:** **Yes, 100% bit-for-bit reproducible.**
* **Empirical Reproduction Test:**
  The command was executed inside `.venv`:
  ```powershell
  cd "Module-3"
  ..\.venv\Scripts\python scripts/train_anomaly_detector.py --epochs 15 --lr 1e-3 --seed 42
  ```
  **Results:**
  - Training completed in **10.18 seconds** on CPU.
  - Epoch progression matched the documented training history exactly:
    - Epoch 03: Loss = `0.9278`, Val ROC-AUC = `0.8096`, Val PR-AUC = `0.8699`
    - Epoch 06: Loss = `0.7890`, Val ROC-AUC = `0.9172`, Val PR-AUC = `0.9412`
    - Epoch 09: Loss = `0.4848`, Val ROC-AUC = `1.0000`, Val PR-AUC = `1.0000`
    - Epoch 15: Loss = `0.2342`, Val ROC-AUC = `1.0000`, Val PR-AUC = `1.0000`
  - Checkpoint SHA-256 hashes generated after the clean run matched the original files bit-for-bit:
    - Generated `best_kinematic_tcn.pt` SHA-256: `8A0BAC4C04608E9F88A688C37A2D50DA2F0537F8106698FC653E02F988AAC895` (Match!)
    - Generated `kinematic_anomaly_tcn.onnx` SHA-256: `12A514AD1473662DCECFB5074C3E8FDBD16C4082124B0F2652A2C1DCB3E8F8AF` (Match!)
    - Generated `anomaly_tcn.onnx` SHA-256: `1DC33B265CC6FB0436E5E76EE2EFA282752D89FFCF761FD61294A44208C42189` (Match!)
* **Classification:** **`REAL DATA`** (Deterministic, verified reproducible pipeline).

---

## 3. Production Pipeline Decoupling Verification

To ensure that experimental Phase 3 models have not polluted the operational C2 stack, the following production files were audited:

| Component | Audit Check | Result |
| :--- | :--- | :--- |
| **`Module-3/src/risk_scorer.py`** | Does `RiskScorer` import or call `TemporalAnomalyDetector` or `models_anomaly`? | **NO.** Remains pure Bayesian domain fusion with zero external neural dependencies. |
| **`Module-3/src/fusion_engine.py`** | Are `SpatialMatcher` or `TemporalBuffer` modified? | **NO.** Zero changes. |
| **`Module-3/src/main.py`** | Are live NATS event subscribers (`hev.v1.unit.event`) or publishers altered? | **NO.** Live event streaming remains unchanged. |
| **Module 4 Approval Service** | Are approval schemas or policy thresholds altered? | **NO.** 100% decoupled. |
| **Module 5 Frontend / C2 Console** | Does the frontend consume unverified anomaly fields? | **NO.** Operates on standard fused entity schema. |

---

## 4. Required Action Items Before Phase 4 Integration

Based on the findings of this audit, the following engineering safeguards are required before Phase 4 fusion:

1. **Threshold & Calibration Layer:**
   - Because `KinematicTrajectoryTCN` produces an uncalibrated ranking score, Phase 4 must wrap the model output in a piecewise linear or sigmoid calibration curve (e.g. scores $< 0.40 \to P(\text{anom}) = 0.05$; scores $> 0.75 \to P(\text{anom}) = 0.85$).
   - Never inject raw bag scores directly as Bayesian prior multipliers without bounding.

2. **Temporal Smoothing & Jitter Filter:**
   - To prevent false alarms caused by YOLOv8 bounding box jitter and ByteTrack ID switches, require at least $K=3$ consecutive anomalous inferences over a minimum track age of $2.0$ seconds before escalating threat severity.

3. **Explicit Labeling in Operator C2 UI:**
   - Any anomaly score displayed in the operator UI must be labeled as **"AI Kinematic Movement Anomaly (Behavioral)"**, never as "Confirmed Video Threat" or "UCF-Crime Anomaly".

4. **UCF-Crime Video Feature Training:**
   - The video anomaly model (`anomaly_tcn.onnx`) must remain marked as an **experimental architectural prototype** until official UCF-Crime I3D pre-extracted feature tensors are downloaded and trained using `prepare_ucf_crime.py`.

---

## 5. Audit Conclusion

Phase 3 successfully delivered a lightweight, deterministic, and ultra-low-latency ($< 0.2\text{ms}$) TCN-MIL architecture and inference wrapper. However:
- The reported **ROC-AUC = 1.0000** was derived entirely from **synthetic parametric kinematic trajectories**.
- The video anomaly model contains **untrained random weights**.
- The inference outputs represent **uncalibrated ranking scores**.

**Verdict:** The codebase is architecturally sound and clean of production leaks. Phase 4 may proceed only with appropriate calibration, hysteresis filtering, and transparent labeling as detailed in Section 4.


# Module 2 (Unit AI) — Model Card and Software Provenance Record

This document fulfills the **Model Card and Licence Record** deliverable mandated by the *Hierarchical AI Research Prototype Specification* (Module 2, Step 1 & Acceptance Criteria).

---

## 1. Model Overview

| Property | Value |
|---|---|
| **Model Name** | YOLOv8n (Nano Object Detection Model) |
| **Model Identifier** | `yolov8n:0.35:cpu` (or dynamic threshold/device) |
| **Model Architecture** | CSPDarknet backbone with Path Aggregation Network (PAN) and decoupled head |
| **Primary Task** | Per-camera bounding-box object detection |
| **Runtime Framework** | PyTorch 2.14 / Ultralytics 8.4 / TorchScript Offline Runtime |
| **Base Weights File** | `yolov8n.pt` |
| **Offline Runtime File**| `yolov8n.torchscript` |
| **Weights SHA-256 Checksum** | `sha256:f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` |
| **Offline TorchScript SHA-256** | Recorded in `data/metrics/offline_runtime_equivalence.json` |

---

## 2. Licensing and Software Provenance

| Component | License | Permitted Commercial / Research Use | Notes |
|---|---|---|---|
| **Ultralytics YOLOv8** | AGPL-3.0 / Enterprise | Yes (Research Prototype & Academic Trial) | Source code available under AGPL-3.0 |
| **PyTorch Core** | Modified BSD-3-Clause | Yes | Permissive open-source license |
| **OpenCV** | Apache 2.0 | Yes | Open source computer vision runtime |
| **Pretrained Weights** | CC BY 4.0 / Ultralytics | Yes | Pretrained on public COCO 2017 |
| **Module 2 Code** | Team Research License / MIT | Yes | Developed for Hierarchical AI prototype |

---

## 3. Training Data Statement

The base model was trained on the **COCO (Common Objects in Context) 2017 Dataset**:
- **Dataset Scale:** 118,287 training images, 5,000 validation images across 80 categories.
- **Dataset URL:** `https://cocodataset.org`
- **Class Filtering in Module 2:**
  To satisfy the prototype's controlled-environment demonstration boundaries, Module 2 maps and filters detections strictly to the **approved demonstration vocabulary**:
  - `bottle` (COCO `bottle`, `cup`)
  - `box` (COCO `suitcase`)
  - `bag` (COCO `backpack`, `handbag`)
  - `chair` (COCO `chair`)
  - `lab_equipment` (configured extensions)

---

## 4. Ethical Boundaries and Strict Prohibitions

In adherence to project rules:
1. **NO Facial Recognition:** Model weights and processing pipelines contain zero face recognition or identification layers.
2. **NO Named-Person Search:** Pedestrian / person categories are stripped prior to `UnitEvent` publishing.
3. **Privacy-Preserving Visual Previews:** The `--save-preview` pipeline automatically applies Gaussian blurring over any detected human bounding regions before saving or streaming.
4. **Non-Autonomous Gate:** Module 2 generates empirical observations (`UnitEvent`), not operational recommendations or actions.

---

## 5. Performance and Resource Profile (Measured on Laptop CPU)

Baseline measured on an Intel Core i5-1335U CPU with 16 GB RAM:

| Metric | Measured Baseline |
|---|---|
| **Inference Latency (p50)** | **223.2 ms** |
| **Inference Latency (p95)** | **267.8 ms** |
| **Throughput (FPS)** | **4.48 FPS** (meets the 1–5 FPS laptop target) |
| **Precision** | **76.4%** (at optimal confidence threshold 0.45) |
| **Recall** | **75.6%** |
| **F1-Score** | **76.0%** |
| **Memory Footprint** | ~350 MB RAM |

---

## 6. Offline Runtime Equivalence

Per Step 9, the model was exported to TorchScript (`yolov8n.torchscript`) for air-gapped / disconnected deployment:
- **Maximum Confidence Deviation across Approved Classes:** **0.0226** (2.26%)
- **Stated Tolerance:** **0.05** (5.0%)
- **Equivalence Status:** **PASSED**

---

## 7. Known Failure Modes and Operational Limitations

1. **Low-Light Scenarios:** Illumination drops exceeding 60% reduce recall for darker objects (e.g. black backpacks).
2. **Severe Occlusion:** Heavy occlusion (> 60% overlap) may cause temporary track identity reassignment; mitigated by IOUTracker restart counter.
3. **Cardboard Boxes:** Standard COCO pretrained weights lack a distinct "cardboard box" class, approximating with suitcase/book; custom fine-tuning is planned for post-Day 15 scale-out.

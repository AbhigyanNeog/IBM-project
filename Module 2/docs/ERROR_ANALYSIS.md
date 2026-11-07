# Module 2 (Unit AI) — Detection Error Analysis

**Dataset Evaluated:** `cam-tabletop-photo` (30 frames, 90 ground truth targets)  
**Configuration:** `conf=0.35`, `nms_iou=0.7`, `imgsz=640`

---

## 1. Executive Summary

| Category | Count | Percentage | Primary Root Cause |
|---|---|---|---|
| **True Positives (TP)** | 90 | 100.0% Recall | Correct foreground detections (bottle, bag, chair) |
| **False Positives (FP)** | 57 | - | High sensitivity on unannotated background & multi-part detections |
| **False Negatives (FN)** | 0 | - | Missed detections |

---

## 2. False Positive Root Cause Breakdown

Total False Positives: **57**

| Root Cause Classification | Count | % of All FPs | Detailed Architectural Explanation |
|---|---|---|---|
| **`MULTI_DETECTION_SUBPART`** | 30 | 52.6% | YOLO's multi-scale anchor-free detection head fires on both the full chair and its upper backrest. Because IoU between the two boxes is 0.22, standard NMS (0.70) preserves both. |
| **`GENUINE_BACKGROUND_OMISSION`** | 27 | 47.4% | A physical office chair is located in the distant background of the laboratory room (~44x89 pixels). YOLO correctly detects it, but the annotation file only labeled foreground objects. |

---

## 3. Class-Specific Error Profiles

1. **`bottle` Class:**
   - **True Positives:** 30 / 30 (100% Recall)
   - **False Positives:** 0 (100% Precision)
   - **Assessment:** Flawless detection. Consistent high confidence (~0.85-0.90) across all 30 frames.

2. **`bag` Class (mapped from COCO `backpack`):**
   - **True Positives:** 30 / 30 (100% Recall)
   - **False Positives:** 0 (100% Precision)
   - **Assessment:** Flawless detection. Consistent confidence (~0.48-0.54), perfect spatial IoU (>0.95).

3. **`chair` Class:**
   - **True Positives:** 30 / 30 (100% Recall at conf=0.35)
   - **False Positives:** 57
   - **Breakdown:**
     - 30 detections are the upper backrest of the foreground chair (IoU ~0.22 with full chair).
     - 27 detections are the distant background office chair (x=0.50, y=0.32).
   - **Assessment:** The detector is NOT hallucinating; all chair detections correspond to actual physical chair structures. The discrepancy is caused by ground-truth annotation omission and loose NMS thresholds.

---

## 4. Mitigation Recommendations

1. **NMS IoU Calibration:** Tightening NMS threshold or adding intra-class containment suppression suppresses duplicate sub-part chair detections.
2. **Resolution Calibration:** Using `imgsz=480` suppresses tiny background noise while boosting foreground chair confidence to 0.62.
3. **Class-Aware Thresholding:** Setting `chair_conf = 0.42` filters distant background chairs while preserving foreground objects.

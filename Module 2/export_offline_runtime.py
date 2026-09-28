"""
Offline Runtime Exporter and Output Equivalence Verifier.

Per the specification (Step 9):
"Export the selected model to the agreed offline runtime and verify output equivalence
within a stated tolerance."
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent
METRICS_DIR = BASE_DIR / "data" / "metrics"


def export_and_verify(weights_path: str = "yolov8n.pt", tolerance: float = 0.05) -> dict:
    from ultralytics import YOLO

    print(f"Loading base PyTorch model from {weights_path}...")
    pt_model = YOLO(weights_path)

    # 1. Export to TorchScript offline format
    print("Exporting model to TorchScript offline format...")
    exported_path = pt_model.export(format="torchscript", imgsz=640)
    print(f"Successfully exported to: {exported_path}")

    # 2. Load both models for comparison
    ts_model = YOLO(exported_path)

    # 3. Test on representative frame
    test_img_path = BASE_DIR / "data" / "tabletop_lab_scene.jpg"
    if not test_img_path.exists():
        test_img = np.ones((480, 640, 3), dtype=np.uint8) * 128
    else:
        test_img = cv2.imread(str(test_img_path))

    # Inference with both models
    r_pt = pt_model.predict(test_img, verbose=False, conf=0.35)[0]
    r_ts = ts_model.predict(test_img, verbose=False, conf=0.35)[0]

    from detector import APPROVED_CLASS_MAP

    # Match corresponding detections by IoU for approved classes
    max_conf_diff = 0.0
    matched_count = 0
    names = r_pt.names

    for b_pt in r_pt.boxes:
        cls_name = names[int(b_pt.cls[0])]
        if cls_name not in APPROVED_CLASS_MAP:
            continue
        pt_box = [float(v) for v in b_pt.xyxy[0]]
        pt_conf = float(b_pt.conf[0])
        best_iou, best_conf_diff = 0.0, 0.0

        for b_ts in r_ts.boxes:
            ts_cls = names[int(b_ts.cls[0])]
            if ts_cls != cls_name:
                continue
            ts_box = [float(v) for v in b_ts.xyxy[0]]
            ts_conf = float(b_ts.conf[0])
            # Intersection over Union
            ix1, iy1 = max(pt_box[0], ts_box[0]), max(pt_box[1], ts_box[1])
            ix2, iy2 = min(pt_box[2], ts_box[2]), min(pt_box[3], ts_box[3])
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            area_pt = (pt_box[2] - pt_box[0]) * (pt_box[3] - pt_box[1])
            area_ts = (ts_box[2] - ts_box[0]) * (ts_box[3] - ts_box[1])
            union = area_pt + area_ts - inter
            iou = inter / union if union > 0 else 0.0

            if iou > best_iou:
                best_iou = iou
                best_conf_diff = abs(pt_conf - ts_conf)

        if best_iou > 0.4:
            matched_count += 1
            if best_conf_diff > max_conf_diff:
                max_conf_diff = best_conf_diff

    equivalent = (matched_count > 0) and (max_conf_diff <= tolerance)

    report = {
        "source_weights": weights_path,
        "exported_format": "torchscript",
        "exported_path": str(exported_path),
        "tolerance": tolerance,
        "pytorch_detections_count": len(r_pt.boxes),
        "torchscript_detections_count": len(r_ts.boxes),
        "max_confidence_deviation": round(max_conf_diff, 5),
        "output_equivalence_passed": equivalent,
    }

    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = METRICS_DIR / "offline_runtime_equivalence.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n--- Offline Runtime Export & Verification ---")
    print(f"Format:                TorchScript")
    print(f"Stated Tolerance:      {tolerance}")
    print(f"Max Conf Deviation:    {max_conf_diff:.4f}")
    print(f"Equivalence Status:    {'PASSED' if equivalent else 'FAILED'}")
    print(f"Saved Report to:       {out_file}\n")
    return report


def main():
    parser = argparse.ArgumentParser(description="Export and verify offline runtime equivalence.")
    parser.add_argument("--weights", default="yolov8n.pt", help="Path to weights file")
    parser.add_argument("--tolerance", type=float, default=0.05, help="Maximum allowed confidence divergence")
    args = parser.parse_args()

    export_and_verify(args.weights, args.tolerance)


if __name__ == "__main__":
    main()

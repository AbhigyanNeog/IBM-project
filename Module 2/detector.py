"""
CPU-baseline detector for Module 2.

Wraps a YOLOv8n model (via ultralytics) and restricts output to the approved
controlled-scene object classes from the problem statement: boxes, bags,
bottles, chairs, laboratory equipment. COCO's pretrained classes cover most
of these directly (backpack, handbag, suitcase, bottle, chair); anything
without a good COCO match (e.g. "lab equipment") should be fine-tuned later
-- flagged below as TODO.

No face recognition, person re-identification, or named-person search is
implemented or permitted here.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# COCO class names -> our approved demonstration vocabulary.
APPROVED_CLASS_MAP = {
    "backpack": "bag",
    "handbag": "bag",
    "suitcase": "box",
    "bottle": "bottle",
    "cup": "bottle",
    "chair": "chair",
}


@dataclass
class Detection:
    class_name: str
    confidence: float
    # normalized [0,1] box: x, y = top-left corner
    x: float
    y: float
    width: float
    height: float


class UnitDetector:
    def __init__(self, weights_path: str = "yolov8n.pt", conf_threshold: float = 0.35, device: str = "cpu"):
        from ultralytics import YOLO  # lazy import
        resolved_path = Path(weights_path)
        if not resolved_path.exists():
            candidate = Path(__file__).resolve().parent / weights_path
            if candidate.exists():
                resolved_path = candidate
        self._weights_path = str(resolved_path)
        self.model = YOLO(self._weights_path)
        self.conf_threshold = conf_threshold
        self.device = device
        self._model_hash: Optional[str] = None
        self.last_inference_ms: float = 0.0

    @property
    def model_id(self) -> str:
        return f"yolov8n:{self.conf_threshold}:{self.device}"

    @property
    def model_hash(self) -> str:
        """sha256 of the weights file, computed once and cached."""
        if self._model_hash is None:
            p = Path(self._weights_path)
            if p.exists():
                h = hashlib.sha256()
                h.update(p.read_bytes())
                self._model_hash = f"sha256:{h.hexdigest()}"
            else:
                self._model_hash = "sha256:" + "0" * 64
        return self._model_hash

    def detect(self, frame) -> list[Detection]:
        detections, _ = self.detect_with_timing(frame)
        return detections

    def detect_with_timing(self, frame) -> tuple[list[Detection], float]:
        """Run inference on one BGR frame (as read by cv2.imread), return
        only detections in APPROVED_CLASS_MAP above the confidence threshold,
        along with inference latency in milliseconds."""
        h, w = frame.shape[:2]
        t0 = time.perf_counter()
        results = self.model.predict(
            frame,
            verbose=False,
            conf=self.conf_threshold,
            device=self.device
        )[0]
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.last_inference_ms = dt_ms

        out: list[Detection] = []
        names = results.names
        for box in results.boxes:
            coco_name = names[int(box.cls[0])]
            mapped = APPROVED_CLASS_MAP.get(coco_name)
            if mapped is None:
                continue  # not an approved class for this demonstration
            conf = float(box.conf[0])
            x1, y1, x2, y2 = [float(v) for v in box.xyxy[0]]
            out.append(Detection(
                class_name=mapped,
                confidence=conf,
                x=max(0.0, min(1.0, x1 / w)),
                y=max(0.0, min(1.0, y1 / h)),
                width=max(0.0, min(1.0, (x2 - x1) / w)),
                height=max(0.0, min(1.0, (y2 - y1) / h)),
            ))
        return out, dt_ms

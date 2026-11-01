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
from typing import List, Optional, Tuple, Union

import cv2
import numpy as np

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

    def detect(self, frame, filter_approved: bool = True, conf_threshold: Optional[float] = None) -> list[Detection]:
        detections, _ = self.detect_with_timing(frame, filter_approved=filter_approved, conf_threshold=conf_threshold)
        return detections

    def detect_with_timing(
        self,
        frame: np.ndarray,
        filter_approved: bool = True,
        conf_threshold: Optional[float] = None
    ) -> tuple[list[Detection], float]:
        """Run inference on one BGR frame, return detections above conf threshold
        along with inference latency in milliseconds."""
        h, w = frame.shape[:2]
        effective_conf = conf_threshold if conf_threshold is not None else self.conf_threshold
        t0 = time.perf_counter()
        results = self.model.predict(
            frame,
            verbose=False,
            conf=effective_conf,
            device=self.device
        )[0]
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.last_inference_ms = dt_ms

        out: list[Detection] = []
        names = results.names
        for box in results.boxes:
            coco_name = names[int(box.cls[0])]
            if filter_approved:
                mapped = APPROVED_CLASS_MAP.get(coco_name)
                if mapped is None:
                    continue  # not an approved class for this demonstration
                final_cls = mapped
            else:
                final_cls = coco_name

            conf = float(box.conf[0])
            x1, y1, x2, y2 = [float(v) for v in box.xyxy[0]]
            out.append(Detection(
                class_name=final_cls,
                confidence=conf,
                x=max(0.0, min(1.0, x1 / w)),
                y=max(0.0, min(1.0, y1 / h)),
                width=max(0.0, min(1.0, (x2 - x1) / w)),
                height=max(0.0, min(1.0, (y2 - y1) / h)),
            ))
        return out, dt_ms

    def annotate_frame(
        self,
        frame: np.ndarray,
        detections: list[Detection],
        latency_ms: Optional[float] = None,
        privacy_blur: bool = True
    ) -> np.ndarray:
        """Annotates frame with bounding boxes, labels, confidences, and applies privacy blur."""
        annotated = frame.copy()
        h, w = annotated.shape[:2]

        # Draw detections
        for det in detections:
            x1 = int(det.x * w)
            y1 = int(det.y * h)
            x2 = int((det.x + det.width) * w)
            y2 = int((det.y + det.height) * h)

            # Privacy rule: if human / person is detected, blur region
            if privacy_blur and det.class_name in ("person", "pedestrian"):
                roi = annotated[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
                if roi.size > 0:
                    kw = max(3, (roi.shape[1] // 3) * 2 + 1)
                    kh = max(3, (roi.shape[0] // 3) * 2 + 1)
                    blurred = cv2.GaussianBlur(roi, (kw, kh), 30)
                    annotated[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = blurred
                    cv2.putText(
                        annotated, "[PRIVACY PROTECTED]", (max(0, x1) + 4, max(15, y1 + 15)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1, cv2.LINE_AA
                    )
                continue

            color = (0, 165, 255)  # Orange
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            label = f"{det.class_name} {det.confidence:.2f}"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
            cv2.rectangle(annotated, (x1, max(20, y1 - th - 6)), (x1 + tw + 6, max(20, y1)), color, -1)
            cv2.putText(annotated, label, (x1 + 3, max(20, y1) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)

        if latency_ms is not None:
            info = f"Latency: {latency_ms:.1f}ms | Objects: {len(detections)}"
            cv2.putText(annotated, info, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 200), 2, cv2.LINE_AA)

        return annotated

    def detect_image(
        self,
        image_input: Union[str, Path, np.ndarray],
        conf_threshold: Optional[float] = None,
        filter_approved: bool = True,
        save_annotated_path: Optional[Union[str, Path]] = None,
    ) -> dict:
        """Run object detection on a single image file or numpy array."""
        if isinstance(image_input, (str, Path)):
            path_str = str(image_input)
            img = cv2.imread(path_str)
            if img is None:
                raise FileNotFoundError(f"Could not load image from {path_str}")
        else:
            img = image_input

        h, w = img.shape[:2]
        detections, dt_ms = self.detect_with_timing(
            img, filter_approved=filter_approved, conf_threshold=conf_threshold
        )

        annotated_path = None
        if save_annotated_path:
            out_p = Path(save_annotated_path)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            annotated_img = self.annotate_frame(img, detections, latency_ms=dt_ms)
            cv2.imwrite(str(out_p), annotated_img)
            annotated_path = str(out_p)

        results = []
        for det in detections:
            results.append({
                "class": det.class_name,
                "confidence": round(det.confidence, 4),
                "bbox": {
                    "x": round(det.x, 4),
                    "y": round(det.y, 4),
                    "width": round(det.width, 4),
                    "height": round(det.height, 4)
                },
                "position": {
                    "center_x": round(det.x + det.width / 2.0, 4),
                    "center_y": round(det.y + det.height / 2.0, 4)
                }
            })

        return {
            "image_size": [w, h],
            "latency_ms": round(dt_ms, 2),
            "detections": results,
            "count": len(results),
            "annotated_path": annotated_path,
        }

    def detect_video(
        self,
        video_input: Union[str, Path],
        output_video_path: Optional[Union[str, Path]] = None,
        conf_threshold: Optional[float] = None,
        filter_approved: bool = True,
        max_frames: Optional[int] = None,
    ) -> dict:
        """Run object detection across a video stream or video file."""
        video_path = Path(video_input)
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found at {video_path}")

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise RuntimeError(f"Unable to open video stream at {video_path}")

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

        writer = None
        if output_video_path:
            out_p = Path(output_video_path)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(str(out_p), fourcc, fps, (width, height))

        frame_count = 0
        total_detections = 0
        latencies = []
        frame_results = []

        t_start = time.perf_counter()
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            frame_count += 1

            dets, dt_ms = self.detect_with_timing(
                frame, filter_approved=filter_approved, conf_threshold=conf_threshold
            )
            latencies.append(dt_ms)
            total_detections += len(dets)

            if writer:
                annotated = self.annotate_frame(frame, dets, latency_ms=dt_ms)
                writer.write(annotated)

            frame_results.append({
                "frame": frame_count,
                "latency_ms": round(dt_ms, 2),
                "detections_count": len(dets),
            })

            if max_frames and frame_count >= max_frames:
                break

        cap.release()
        if writer:
            writer.release()

        total_time = time.perf_counter() - t_start
        actual_fps = round(frame_count / total_time, 2) if total_time > 0 else 0.0

        return {
            "video_path": str(video_path),
            "output_video_path": str(output_video_path) if output_video_path else None,
            "processed_frames": frame_count,
            "total_detections": total_detections,
            "average_latency_ms": round(float(np.mean(latencies)), 2) if latencies else 0.0,
            "throughput_fps": actual_fps,
            "frame_results": frame_results[:100],  # sample preview
        }

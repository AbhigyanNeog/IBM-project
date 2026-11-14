#!/usr/bin/env python3
"""NEXORA: Live Camera Real-Time Threat & Risk Detector.

Supports:
1. Laptop webcam (camera index 0 or 1).
2. Phone camera via DroidCam / Iriun webcam driver (camera index 1 or 2).
3. Phone camera via IP Webcam stream (e.g. http://192.168.1.X:8080/video).
4. Real-time YOLOv8 object detection + ByteTrack tracking.
5. Real-time Module 3 Domain Fusion & Threat Scoring (LOW, MEDIUM, HIGH).
6. Ethical Privacy Shield (automatically blurs human faces/bodies).
7. Interactive live display HUD with threat alerts and bounding boxes.

Controls:
- Press 'q' or 'ESC' on the live video window to stop.
- Press 's' to save a threat snapshot image to disk.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

# Ensure project modules are resolvable
REPO_ROOT = Path(__file__).resolve().parent
MODULE1_SRC = REPO_ROOT / "Module 1" / "src"
MODULE2_DIR = REPO_ROOT / "Module 2"
MODULE3_DIR = REPO_ROOT / "Module-3"

for p in [str(MODULE1_SRC), str(MODULE2_DIR), str(MODULE3_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from detector import Detection, UnitDetector
from tracker import ByteTracker
from src.models import CommonEnvelope, RiskLevel, AlertStatus
from src.service import DomainFusionService
from unit_ai_service import apply_privacy_blur

# Threat level color palette (BGR)
COLOR_SAFE = (0, 220, 0)       # Green
COLOR_LOW = (0, 200, 100)      # Light Green
COLOR_MEDIUM = (0, 165, 255)   # Amber / Orange
COLOR_HIGH = (0, 0, 255)       # Red
COLOR_CRITICAL = (255, 0, 255) # Magenta


def get_threat_color(risk_level: str | RiskLevel) -> Tuple[int, int, int]:
    lvl = risk_level.value if hasattr(risk_level, "value") else str(risk_level).upper()
    if lvl == "CRITICAL":
        return COLOR_CRITICAL
    if lvl == "HIGH":
        return COLOR_HIGH
    if lvl == "MEDIUM":
        return COLOR_MEDIUM
    if lvl == "LOW":
        return COLOR_LOW
    return COLOR_SAFE


def run_live_threat_detector(
    camera_source: str | int = 0,
    conf_threshold: float = 0.25,
    source_id: str = "live-cam-01",
    filter_approved: bool = False,
    output_dir: Optional[Path] = None,
):
    output_dir = output_dir or (REPO_ROOT / "data" / "live_threats")
    output_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 75)
    print("  NEXORA LIVE CAMERA THREAT & RISK DETECTOR")
    print(f"  Camera Source     : {camera_source}")
    print(f"  Confidence Cutoff : {conf_threshold}")
    print(f"  Privacy Shield    : Active (Human faces automatically blurred)")
    print(f"  Outputs Directory : {output_dir}")
    print("  Press 'q' or 'ESC' to exit | Press 's' to save current frame snapshot")
    print("=" * 75)

    # Initialize video capture (numeric device index or stream URL)
    try:
        cam_idx = int(camera_source)
        cap = cv2.VideoCapture(cam_idx)
    except ValueError:
        cap = cv2.VideoCapture(str(camera_source))

    if not cap.isOpened():
        print(f"\n[ERROR] Unable to open camera source: {camera_source}")
        print("Troubleshooting tips:")
        print("  1. If using Laptop Webcam: make sure index 0 is not used by Zoom/Teams/Browser.")
        print("  2. If using Phone via DroidCam/Iriun: try index 1 (--camera 1) or index 2.")
        print("  3. If using Phone via IP Webcam: verify URL e.g. --camera 'http://192.168.1.15:8080/video'")
        return

    # Set frame dimensions for fast CPU inference
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    # Initialize Detector, Tracker, and Domain Fusion Engine
    print("\n[+] Loading YOLOv8n detector model...")
    weights_path = MODULE2_DIR / "yolov8n.pt"
    detector = UnitDetector(weights_path=str(weights_path), conf_threshold=conf_threshold, device="cpu")
    tracker = ByteTracker(source_id=source_id)
    fusion_svc = DomainFusionService()

    run_id = f"live-run-{uuid.uuid4().hex[:8]}"
    frame_seq = 0
    total_alerts_emitted = 0
    recent_alerts: List[Dict[str, Any]] = []

    try:
        while True:
            ret, frame = cap.read()
            if not ret or frame is None:
                print("\n[WARN] Failed to read frame from camera stream. Reconnecting...")
                time.sleep(0.5)
                continue

            frame_seq += 1
            t_start = time.perf_counter()
            h, w = frame.shape[:2]

            # 1. Object Detection (YOLOv8)
            detections, dt_ms = detector.detect_with_timing(
                frame,
                conf_threshold=conf_threshold,
                filter_approved=filter_approved,
            )

            # 2. Privacy Shield: Detect humans to blur them
            raw_pred = detector.model.predict(
                frame,
                verbose=False,
                conf=0.30,
                device="cpu",
                classes=[0],  # COCO class 0 = person
            )[0]
            privacy_frame = apply_privacy_blur(frame, raw_pred)

            # 3. ByteTrack Tracking
            tracked = tracker.update(detections, frame_idx=frame_seq, timestamp=datetime.now(timezone.utc).isoformat())

            # 4. Domain Fusion Threat Scoring
            frame_threats = []
            max_risk_level = "SAFE"
            max_risk_score = 0.0
            captured_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

            for tr in tracked:
                ue_payload = {
                    "event_id": str(uuid.uuid4()),
                    "parent_frame_id": f"frame-{frame_seq}",
                    "source_id": source_id,
                    "model_id": detector.model_id,
                    "model_hash": detector.model_hash,
                    "class": tr.class_name,
                    "track_id": tr.track_id,
                    "confidence": tr.confidence,
                    "region": {
                        "x": tr.x,
                        "y": tr.y,
                        "width": tr.width,
                        "height": tr.height,
                        "zone": "ZONE_DEFAULT",
                    },
                    "observed_at": captured_at,
                }
                envelope = CommonEnvelope(
                    message_id=str(uuid.uuid4()),
                    message_type="UnitEvent",
                    schema_version="1.0.0",
                    run_id=run_id,
                    producer="live-threat-detector",
                    produced_at=captured_at,
                    correlation_id=str(uuid.uuid4()),
                    payload=ue_payload,
                )

                alert = fusion_svc.process_unit_event(envelope)
                if alert:
                    total_alerts_emitted += 1
                    risk_str = alert.risk_level.value if hasattr(alert.risk_level, "value") else str(alert.risk_level)
                    score = float(alert.risk_score)
                    frame_threats.append({
                        "track": tr,
                        "alert": alert,
                        "risk_level": risk_str,
                        "risk_score": score,
                    })
                    if score > max_risk_score:
                        max_risk_score = score
                        max_risk_level = risk_str

            # 5. Render HUD & Overlays
            display = privacy_frame.copy()

            # Draw tracked objects and threat badges
            for item in frame_threats:
                tr = item["track"]
                risk_lvl = item["risk_level"]
                score = item["risk_score"]
                color = get_threat_color(risk_lvl)

                x1 = int(tr.x * w)
                y1 = int(tr.y * h)
                bw = int(tr.width * w)
                bh = int(tr.height * h)
                x2 = min(w - 1, x1 + bw)
                y2 = min(h - 1, y1 + bh)

                # Bounding Box
                cv2.rectangle(display, (x1, y1), (x2, y2), color, 2)

                # Label badge with Threat Assessment
                label = f"{tr.class_name.upper()} | {risk_lvl} ({score:.2f})"
                (lw, lh), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
                cv2.rectangle(display, (x1, max(0, y1 - 20)), (x1 + lw + 6, max(20, y1)), color, -1)
                cv2.putText(display, label, (x1 + 3, max(15, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)

            # Top HUD Bar
            elapsed_ms = (time.perf_counter() - t_start) * 1000.0
            fps = 1000.0 / max(1.0, elapsed_ms)

            # Semi-transparent top bar
            overlay = display.copy()
            cv2.rectangle(overlay, (0, 0), (w, 48), (20, 20, 25), -1)
            cv2.addWeighted(overlay, 0.75, display, 0.25, 0, display)

            hud_color = get_threat_color(max_risk_level)
            cv2.putText(display, f"NEXORA THREAT MONITOR", (12, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.putText(display, f"THREAT LEVEL: {max_risk_level} (Max Score: {max_risk_score:.2f})", (12, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.55, hud_color, 2, cv2.LINE_AA)

            status_str = f"FPS: {fps:.1f} | Objects: {len(frame_threats)} | Latency: {elapsed_ms:.1f}ms"
            (sw, _), _ = cv2.getTextSize(status_str, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
            cv2.putText(display, status_str, (w - sw - 12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)

            # Show window
            cv2.imshow("NEXORA - Live Camera Threat & Risk Monitor (Press 'q' to Quit)", display)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord('q'), ord('Q'), 27):  # 'q' or ESC
                break
            elif key in (ord('s'), ord('S')):    # Save frame snapshot
                snap_path = output_dir / f"snapshot_{int(time.time())}.jpg"
                cv2.imwrite(str(snap_path), display)
                print(f"[+] Saved snapshot to {snap_path}")

    finally:
        cap.release()
        cv2.destroyAllWindows()

    print("\n" + "=" * 75)
    print("  LIVE THREAT MONITORING CONCLUDED")
    print(f"  Total Processed Frames : {frame_seq}")
    print(f"  Total Threat Alerts    : {total_alerts_emitted}")
    print("=" * 75)


def main():
    parser = argparse.ArgumentParser(description="NEXORA Live Camera Real-Time Threat Detector")
    parser.add_argument(
        "--camera",
        default="0",
        help="Camera device index (0 = laptop webcam, 1 = external/phone webcam) or IP stream URL (default: 0)",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.25,
        help="Confidence threshold for YOLOv8 (default: 0.25)",
    )
    parser.add_argument(
        "--source-id",
        default="live-cam-01",
        help="Source identifier for camera feed",
    )
    parser.add_argument(
        "--all-classes",
        action="store_true",
        help="Detect all object classes (backpacks, bottles, cell phones, chairs, etc.)",
    )
    args = parser.parse_args()

    run_live_threat_detector(
        camera_source=args.camera,
        conf_threshold=args.conf,
        source_id=args.source_id,
        filter_approved=not args.all_classes,
    )


if __name__ == "__main__":
    main()


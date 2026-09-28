"""
Live Interactive Webcam Demo for Module 2 (Unit AI).

Features:
1. Live camera capture from your laptop webcam (device index 0).
2. Real-time object detection (YOLOv8n) and IOU tracking on permitted classes:
   - Water bottles / cups
   - Backpacks / bags
   - Chairs
   - Boxes / lab equipment
3. Strict Privacy Shield:
   - When a person/face enters the camera view, it is automatically BLURRED
     with a [PRIVACY PROTECTED] label to strictly comply with the project's
     ethical non-surveillance requirement.
4. Real-time telemetry: displays FPS, inference latency, and active track IDs.
5. Emits schema-compliant UnitEvents to data/unit_events/live-webcam.jsonl.

Controls:
- Press 'q' or 'ESC' to exit the live window.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import cv2

from detector import UnitDetector
from schemas import BoundingRegion, UnitEvent, new_id, now_iso, wrap
from tracker import IOUTracker
from unit_ai_service import apply_privacy_blur, render_preview_frame

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "data" / "unit_events"


def run_live_webcam(camera_index: int = 0, conf_threshold: float = 0.35, source_id: str = "live-webcam", save_preview: bool = True):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / f"{source_id}.jsonl"

    print("=" * 65)
    print(f" STARTING LIVE WEBCAM DEMO (Camera Index: {camera_index})")
    print(" Permitted demonstration classes: bottle, bag, chair, box")
    print(" Privacy rule: Faces/persons are automatically blurred")
    print(" Press 'q' or 'ESC' on the video window to stop.")
    print("=" * 65)

    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        print(f"\n[ERROR] Could not access webcam at index {camera_index}.")
        print("Check that no other app (e.g. Zoom, Teams) is using your camera.")
        return

    # Set 640x480 for fast laptop CPU inference
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    detector = UnitDetector(conf_threshold=conf_threshold, device="cpu")
    tracker = IOUTracker(source_id=source_id)

    frame_seq = 0
    total_events = 0
    run_id = new_id()

    with out_file.open("w", encoding="utf-8") as out:
        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    print("\n[INFO] Camera feed ended or frame could not be read.")
                    break

                t0 = time.perf_counter()

                # 1. Detect approved classes
                detections, lat_ms = detector.detect_with_timing(frame)

                # 2. Track objects across frames
                assigned = tracker.update(detections)

                # 3. Predict full scene to find and blur any human for privacy compliance
                raw_pred = detector.model(frame, verbose=False, conf=conf_threshold, device="cpu")[0]

                # 4. Emit UnitEvent messages
                frame_records = []
                mock_parent_id = new_id()

                for det, track_id in assigned:
                    frame_records.append((det, track_id, None))
                    ue = UnitEvent(
                        parent_frame_id=mock_parent_id,
                        model_id=detector.model_id,
                        model_hash=detector.model_hash,
                        **{"class": det.class_name},
                        track_id=track_id,
                        confidence=det.confidence,
                        region=BoundingRegion(x=det.x, y=det.y, width=det.width, height=det.height),
                        observed_at=now_iso(),
                    )
                    env = wrap(ue, message_type="UnitEvent", run_id=run_id, producer="module2-live-webcam")
                    out.write(env.model_dump_json() + "\n")
                    total_events += 1

                fps = 1.0 / (time.perf_counter() - t0)

                # 5. Render interactive preview with privacy blur
                preview = render_preview_frame(
                    frame, frame_records, raw_results=raw_pred,
                    latency_ms=lat_ms, frame_seq=frame_seq
                )

                # Auto-save frames when objects are detected so you can inspect them on disk
                if save_preview and len(detections) > 0:
                    preview_dir = BASE_DIR / "data" / "previews" / source_id
                    preview_dir.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(preview_dir / f"{frame_seq:06d}.jpg"), preview)

                # Add FPS counter to display
                cv2.putText(preview, f"FPS: {fps:.1f}", (preview.shape[1] - 110, 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1, cv2.LINE_AA)

                cv2.imshow("Module 2 — Unit AI Live Camera (Press 'q' to Exit)", preview)

                key = cv2.waitKey(1) & 0xFF
                if key in (ord('q'), ord('Q'), 27):  # 'q' or ESC
                    break

                frame_seq += 1

        finally:
            cap.release()
            cv2.destroyAllWindows()

    print("\n" + "=" * 65)
    print(" LIVE WEBCAM SESSION CONCLUDED")
    print(f" Captured Frames: {frame_seq}")
    print(f" Emitted UnitEvents: {total_events}")
    print(f" Events Logged to: {out_file}")
    print("=" * 65 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Live Webcam Demo for Module 2.")
    parser.add_argument("--camera", type=int, default=0, help="Webcam device index (default: 0)")
    parser.add_argument("--conf", type=float, default=0.35, help="Confidence threshold (default: 0.35)")
    parser.add_argument("--source-id", default="live-webcam", help="Source ID tag")
    parser.add_argument("--no-save-preview", action="store_true", help="Disable auto-saving detection preview frames")
    args = parser.parse_args()

    run_live_webcam(
        camera_index=args.camera,
        conf_threshold=args.conf,
        source_id=args.source_id,
        save_preview=not args.no_save_preview,
    )


if __name__ == "__main__":
    main()

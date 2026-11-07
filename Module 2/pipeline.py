"""
End-to-End Inference, Tracking, and UnitEvent Pipeline for Module 2.

Integrates:
1. Pretrained YOLOv8 detection on CPU.
2. ByteTrack multi-object tracking with trajectory history, velocity, and direction.
3. Strict schema-compliant UnitEvent generation with parent-frame lineage.
4. Persistent SQLite storage of observations, tracks, and events.
5. Annotated image/video export with automatic privacy protection.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Dict, List, Optional, Union

import cv2
import numpy as np

from database import Database
from detector import Detection, UnitDetector
from schemas import BoundingRegion, UnitEvent, new_id, now_iso, wrap
from tracker import ByteTracker, TrackedObject

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUT_DIR = BASE_DIR / "data" / "outputs"


class UnitAIPipeline:
    def __init__(
        self,
        weights_path: str = "yolov8n.pt",
        conf_threshold: float = 0.35,
        device: str = "cpu",
        db_path: Optional[str | Path] = None,
        filter_approved: bool = True,
    ):
        self.detector = UnitDetector(weights_path=weights_path, conf_threshold=conf_threshold, device=device)
        self.db = Database(db_path=db_path)
        self.filter_approved = filter_approved

    def process_image(
        self,
        image_path: Union[str, Path],
        source_id: str = "img-source-1",
        parent_frame_id: Optional[str] = None,
        save_annotated_path: Optional[Union[str, Path]] = None,
        conf_threshold: Optional[float] = None,
    ) -> dict:
        """Processes a single static image, generates detections, UnitEvents, and persists to DB."""
        parent_frame_id = parent_frame_id or new_id()
        det_result = self.detector.detect_image(
            image_input=image_path,
            conf_threshold=conf_threshold,
            filter_approved=self.filter_approved,
            save_annotated_path=save_annotated_path,
        )

        img_p = Path(image_path)
        tracker = ByteTracker(source_id=source_id)

        # Convert raw detections into Detection objects for tracker
        detection_objs = []
        for d in det_result["detections"]:
            detection_objs.append(
                Detection(
                    class_name=d["class"],
                    confidence=d["confidence"],
                    x=d["bbox"]["x"],
                    y=d["bbox"]["y"],
                    width=d["bbox"]["width"],
                    height=d["bbox"]["height"],
                )
            )

        tracked = tracker.update(detection_objs, frame_idx=1, timestamp=now_iso())
        emitted_events: List[dict] = []

        for tr in tracked:
            ue = UnitEvent(
                parent_frame_id=parent_frame_id,
                source_id=source_id,
                model_id=self.detector.model_id,
                model_hash=self.detector.model_hash,
                **{"class": tr.class_name},
                track_id=tr.track_id,
                confidence=tr.confidence,
                region=BoundingRegion(x=tr.x, y=tr.y, width=tr.width, height=tr.height),
                position={"center_x": round(tr.center_x, 4), "center_y": round(tr.center_y, 4)},
                velocity=round(tr.velocity_mag, 4),
                direction=round(tr.direction, 2),
                track_history=tr.history,
                observed_at=now_iso(),
                attributes={
                    "kinematics": tr.get_kinematics_dict(),
                },
                provenance={
                    "source_id": source_id,
                    "image_path": str(img_p),
                    "parent_frame_id": parent_frame_id,
                    "model_id": self.detector.model_id,
                }
            )

            # Persist observation, track, and UnitEvent in SQLite
            self.db.save_observation(
                event_id=ue.event_id,
                source_id=source_id,
                parent_frame_id=parent_frame_id,
                class_name=tr.class_name,
                confidence=tr.confidence,
                x=tr.x, y=tr.y, w=tr.width, h=tr.height,
                observed_at=ue.observed_at
            )
            self.db.save_track(
                track_id=tr.track_id,
                source_id=source_id,
                class_name=tr.class_name,
                first_seen=ue.observed_at,
                last_seen=ue.observed_at,
                hits=tr.hits,
                misses=tr.misses,
                velocity=tr.velocity,
                direction=tr.direction,
                history=tr.history,
            )
            self.db.save_unit_event(ue)
            emitted_events.append(ue.model_dump(by_alias=True))

        return {
            "source_id": source_id,
            "parent_frame_id": parent_frame_id,
            "latency_ms": det_result["latency_ms"],
            "image_size": det_result["image_size"],
            "objects_detected": len(detection_objs),
            "events_emitted": len(emitted_events),
            "annotated_path": det_result["annotated_path"],
            "unit_events": emitted_events,
        }

    def process_video(
        self,
        video_path: Union[str, Path],
        source_id: str = "video-cam-1",
        output_annotated_path: Optional[Union[str, Path]] = None,
        max_frames: Optional[int] = None,
        conf_threshold: Optional[float] = None,
    ) -> dict:
        """Processes a video stream with detection, ByteTracking, and UnitEvent SQLite emission."""
        v_path = Path(video_path)
        if not v_path.exists():
            raise FileNotFoundError(f"Video file {video_path} does not exist.")

        cap = cv2.VideoCapture(str(v_path))
        if not cap.isOpened():
            raise RuntimeError(f"Could not open video file {video_path}")

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

        writer = None
        if output_annotated_path:
            out_p = Path(output_annotated_path)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(str(out_p), fourcc, fps, (width, height))

        tracker = ByteTracker(source_id=source_id)
        frame_idx = 0
        total_events = 0
        latencies = []
        all_unit_events = []

        t_start = time.perf_counter()

        while True:
            ret, frame = cap.read()
            if not ret:
                break
            frame_idx += 1
            frame_time = now_iso()
            parent_frame_id = f"{source_id}-f{frame_idx:06d}"

            # 1. Detection
            dets, dt_ms = self.detector.detect_with_timing(
                frame, filter_approved=self.filter_approved, conf_threshold=conf_threshold
            )
            latencies.append(dt_ms)

            # 2. Tracking with ByteTrack
            tracked = tracker.update(dets, frame_idx=frame_idx, timestamp=frame_time)

            # 3. UnitEvent Generation & Persistence
            for tr in tracked:
                ue = UnitEvent(
                    parent_frame_id=parent_frame_id,
                    source_id=source_id,
                    model_id=self.detector.model_id,
                    model_hash=self.detector.model_hash,
                    **{"class": tr.class_name},
                    track_id=tr.track_id,
                    confidence=tr.confidence,
                    region=BoundingRegion(x=tr.x, y=tr.y, width=tr.width, height=tr.height),
                    position={"center_x": round(tr.center_x, 4), "center_y": round(tr.center_y, 4)},
                    velocity=round(tr.velocity_mag, 4),
                    direction=round(tr.direction, 2),
                    track_history=tr.history,
                    observed_at=frame_time,
                    attributes={
                        "kinematics": tr.get_kinematics_dict(),
                    },
                    provenance={
                        "source_id": source_id,
                        "frame_idx": frame_idx,
                        "parent_frame_id": parent_frame_id,
                    }
                )

                self.db.save_observation(
                    event_id=ue.event_id,
                    source_id=source_id,
                    parent_frame_id=parent_frame_id,
                    class_name=tr.class_name,
                    confidence=tr.confidence,
                    x=tr.x, y=tr.y, w=tr.width, h=tr.height,
                    observed_at=frame_time
                )
                self.db.save_track(
                    track_id=tr.track_id,
                    source_id=source_id,
                    class_name=tr.class_name,
                    first_seen=tr.history[0]["t"] or frame_time,
                    last_seen=frame_time,
                    hits=tr.hits,
                    misses=tr.misses,
                    velocity=tr.velocity,
                    direction=tr.direction,
                    history=tr.history,
                )
                self.db.save_unit_event(ue)
                total_events += 1
                if len(all_unit_events) < 50:  # store sample for return payload
                    all_unit_events.append(ue.model_dump(by_alias=True))

            # 4. Annotation & Privacy Blur
            if writer:
                annotated = frame.copy()
                # Apply privacy protection on human regions
                annotated = self.detector.annotate_frame(annotated, dets, latency_ms=dt_ms)
                # Render track tags
                for tr in tracked:
                    x1 = int(tr.x * width)
                    y1 = int(tr.y * height)
                    tag = f"ID:{tr.track_id.split('-')[-2]} v:{tr.velocity:.2f}"
                    cv2.putText(annotated, tag, (x1 + 2, y1 - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 0), 1)
                writer.write(annotated)

            if max_frames and frame_idx >= max_frames:
                break

        cap.release()
        if writer:
            writer.release()

        total_elapsed = time.perf_counter() - t_start
        throughput = round(frame_idx / total_elapsed, 2) if total_elapsed > 0 else 0.0

        return {
            "source_id": source_id,
            "video_path": str(v_path),
            "output_annotated_path": str(output_annotated_path) if output_annotated_path else None,
            "processed_frames": frame_idx,
            "total_unit_events_emitted": total_events,
            "unique_tracks_count": len(tracker.tracked_objects),
            "throughput_fps": throughput,
            "average_latency_ms": round(float(np.mean(latencies)), 2) if latencies else 0.0,
            "sample_unit_events": all_unit_events[:10],
        }


def main():
    parser = argparse.ArgumentParser(description="Unit AI (Module 2) Pipeline Runner")
    parser.add_argument("--image", default=None, help="Path to image to process")
    parser.add_argument("--video", default=None, help="Path to video to process")
    parser.add_argument("--source-id", default="cli-cam-1", help="Source ID identifier")
    parser.add_argument("--conf", type=float, default=0.35, help="Confidence threshold")
    parser.add_argument("--out", default=None, help="Output annotated image/video path")
    parser.add_argument("--max-frames", type=int, default=50, help="Max video frames to process")
    args = parser.parse_args()

    pipeline = UnitAIPipeline(conf_threshold=args.conf)

    if args.image:
        out_img = args.out or "data/outputs/annotated_image.jpg"
        print(f"Processing image {args.image}...")
        res = pipeline.process_image(args.image, source_id=args.source_id, save_annotated_path=out_img)
        print(f"Done! Emitted {res['events_emitted']} UnitEvents in {res['latency_ms']} ms.")
        print(f"Annotated output saved to: {res['annotated_path']}")
    elif args.video:
        out_vid = args.out or "data/outputs/annotated_video.mp4"
        print(f"Processing video {args.video} (max {args.max_frames} frames)...")
        res = pipeline.process_video(
            args.video, source_id=args.source_id, output_annotated_path=out_vid, max_frames=args.max_frames
        )
        print(f"Done! Processed {res['processed_frames']} frames @ {res['throughput_fps']} FPS.")
        print(f"Emitted {res['total_unit_events_emitted']} UnitEvents across {res['unique_tracks_count']} tracks.")
        print(f"Annotated video saved to: {res['output_annotated_path']}")
    else:
        print("Please provide --image or --video. Running default test image...")
        res = pipeline.process_image("data/tabletop_lab_scene.jpg", save_annotated_path="data/outputs/demo_tabletop.jpg")
        print(f"Default run complete: {res['objects_detected']} objects detected, {res['events_emitted']} events emitted.")


if __name__ == "__main__":
    main()


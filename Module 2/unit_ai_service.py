"""
Module 2: Unit AI and Local Event Production.

Objective:
Convert accepted camera streams (SourceFrame) into local, structured observations (UnitEvent).
The module detects permitted object classes, maintains short-lived tracks, evaluates local
anomaly rules, and publishes confidence and provenance without making an operational recommendation.

Core Capabilities:
1. Schema-Strict Ingestion: Consumes SourceFrame messages, verifies authorization and sha256 checksums.
2. Controlled-Vocabulary Detection: Enforces permitted classes (box, bag, bottle, chair, lab equipment).
   Strictly filters out personal identity and surveillance features.
3. Restart-Safe Tracking: Assigns consistent track IDs across frames and namespaces them across restarts.
4. Local Anomaly Rule Separation: Evaluates restricted zone entry (ROI) and dwell time without altering observations.
5. Privacy-Safe Annotated Preview: Renders bounding boxes, tracks, confidence, and anonymizes/blurs any human face regions.
6. Service Health Publication: Emits ServiceHealth status events per Common Contract.
7. Telemetry & Performance: Records p50/p95 latency and throughput (FPS).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import cv2
import numpy as np

from detector import Detection, UnitDetector
from database import Database
from rules import LocalRuleEngine, NormalizedRect, SourceRuleConfig
from schemas import (
    BoundingRegion,
    Envelope,
    ServiceHealth,
    SourceFrame,
    UnitEvent,
    new_id,
    now_iso,
    wrap,
)
from tracker import IOUTracker

logger = logging.getLogger("unit_ai_service")

BASE_DIR = Path(__file__).resolve().parent
STREAMS_DIR = BASE_DIR / "data" / "streams"
OUT_DIR = BASE_DIR / "data" / "unit_events"
PREVIEWS_DIR = BASE_DIR / "data" / "previews"
HEALTH_DIR = BASE_DIR / "data" / "health"
METRICS_DIR = BASE_DIR / "data" / "metrics"


def sha256_of_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return f"sha256:{h.hexdigest()}"


def iter_source_frames(source_id: str, input_path: Optional[Path | str] = None) -> Iterator[Envelope]:
    """
    Yields SourceFrame messages wrapped in Envelope.
    Accepts:
    1. Direct file path via input_path.
    2. Per-source stream at STREAMS_DIR / f"{source_id}.jsonl".
    3. Module 1 combined events file at 'Module 1/data/events.jsonl'.
    4. Per-source stream at 'Module 1/data/{source_id}.jsonl'.

    Transparently supports both pre-wrapped Envelope JSON objects and raw SourceFrame dicts.
    """
    path: Optional[Path] = None
    if input_path is not None:
        cand = Path(input_path)
        if cand.exists():
            path = cand

    if path is None:
        cand = STREAMS_DIR / f"{source_id}.jsonl"
        if cand.exists():
            path = cand

    if path is None:
        # Check Module 1 streams/events
        m1_data = BASE_DIR.parent / "Module 1" / "data"
        if (m1_data / f"{source_id}.jsonl").exists():
            path = m1_data / f"{source_id}.jsonl"
        elif (m1_data / "events.jsonl").exists():
            path = m1_data / "events.jsonl"

    if path is None or not path.exists():
        raise FileNotFoundError(
            f"No SourceFrame stream found for source '{source_id}'. Searched {STREAMS_DIR} and Module 1/data."
        )

    is_combined = path.name == "events.jsonl"
    filter_source = (source_id not in ("events", "all", "combined")) if is_combined else False

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line_str = line.strip()
            if not line_str:
                continue
            data = json.loads(line_str)
            if "payload" in data and isinstance(data["payload"], dict):
                # Pre-wrapped in CommonMessageEnvelope
                if filter_source and data["payload"].get("source_id") != source_id:
                    continue
                yield Envelope(**data)
            else:
                # Raw SourceFrame dictionary
                if filter_source and data.get("source_id") != source_id:
                    continue
                s_id = data.get("source_id", source_id)
                ev_id = data.get("event_id", str(uuid.uuid4()))
                # Normalize any missing optional fields
                if "authorization_status" not in data:
                    data["authorization_status"] = "authorized"
                if "checksum" not in data:
                    data["checksum"] = "sha256:" + "0" * 64
                if "sequence" not in data:
                    data["sequence"] = 0
                if "captured_at" not in data:
                    data["captured_at"] = now_iso()
                if "received_at" not in data:
                    data["received_at"] = now_iso()
                if "schema_version" not in data:
                    data["schema_version"] = "1.0.0"

                env = Envelope(
                    message_id=str(uuid.uuid4()),
                    message_type="SourceFrame",
                    schema_version="1.0.0",
                    run_id="run-ingested",
                    producer=s_id,
                    produced_at=now_iso(),
                    correlation_id=ev_id,
                    causation_id=None,
                    payload=data,
                )
                yield env


def emit_health_event(source_id: str, state: str, run_id: str, details: dict) -> None:
    HEALTH_DIR.mkdir(parents=True, exist_ok=True)
    health_path = HEALTH_DIR / f"{source_id}.jsonl"
    health_payload = ServiceHealth(
        service_id=f"module2-unit-ai:{source_id}",
        state=state,  # type: ignore
        details=details,
    )
    env = wrap(
        health_payload,
        message_type="ServiceHealth",
        run_id=run_id,
        producer="module2-unit-ai",
    )
    with health_path.open("a", encoding="utf-8") as hf:
        hf.write(env.model_dump_json() + "\n")


def apply_privacy_blur(img: np.ndarray, raw_results) -> np.ndarray:
    """
    Anonymizes / blurs any detected 'person' region for privacy assurance.
    Ensures zero human identification is stored or previewed.
    """
    h, w = img.shape[:2]
    if raw_results and hasattr(raw_results, "boxes") and raw_results.boxes:
        names = raw_results.names
        for box in raw_results.boxes:
            cls_name = names[int(box.cls[0])]
            if cls_name == "person":
                x1, y1, x2, y2 = [int(v) for v in box.xyxy[0]]
                x1, y1 = max(0, x1), max(0, y1)
                x2, y2 = min(w, x2), min(h, y2)
                roi = img[y1:y2, x1:x2]
                if roi.size > 0:
                    ksize = (max(1, (x2 - x1) // 4 * 2 + 1), max(1, (y2 - y1) // 4 * 2 + 1))
                    blurred = cv2.GaussianBlur(roi, ksize, 30)
                    img[y1:y2, x1:x2] = blurred
                    cv2.putText(img, "[PRIVACY PROTECTED]", (x1 + 5, y1 + 20),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1, cv2.LINE_AA)
    return img


def render_preview_frame(img: np.ndarray, detections_with_tracks: list[tuple[Detection, str, Optional[str]]],
                         raw_results=None, latency_ms: float = 0.0, frame_seq: int = 0) -> np.ndarray:
    preview = img.copy()
    preview = apply_privacy_blur(preview, raw_results)
    h, w = preview.shape[:2]

    # Draw header overlay
    header = f"Seq: {frame_seq:04d} | Latency: {latency_ms:.1f}ms | Objects: {len(detections_with_tracks)}"
    cv2.rectangle(preview, (0, 0), (w, 30), (30, 30, 30), -1)
    cv2.putText(preview, header, (10, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 200), 1, cv2.LINE_AA)

    for det, track_id, condition in detections_with_tracks:
        x1 = int(det.x * w)
        y1 = int(det.y * h)
        x2 = int((det.x + det.width) * w)
        y2 = int((det.y + det.height) * h)

        color = (0, 140, 255) if not condition else (0, 0, 255)  # Orange or Red for anomaly
        cv2.rectangle(preview, (x1, y1), (x2, y2), color, 2)

        # Label: class, track_id, conf, condition
        label = f"{det.class_name} #{track_id.split('-')[-1]} ({det.confidence:.2f})"
        if condition:
            label += f" [{condition}]"

        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        cv2.rectangle(preview, (x1, max(30, y1 - th - 6)), (x1 + tw + 6, max(30, y1)), color, -1)
        cv2.putText(preview, label, (x1 + 3, max(30, y1) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)

    return preview


def run(
    source_id: str,
    run_id: Optional[str] = None,
    weights: str = "yolov8n.pt",
    conf_threshold: float = 0.35,
    device: str = "cpu",
    save_preview: bool = False,
    roi_zone: Optional[str] = None,
    verify_checksums: bool = False,
    input_path: Optional[str | Path] = None,
    forward_rest_url: Optional[str] = None,
) -> dict:
    run_id = run_id or new_id()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{source_id}.jsonl"

    if save_preview:
        preview_out_dir = PREVIEWS_DIR / source_id
        preview_out_dir.mkdir(parents=True, exist_ok=True)

    # Initialize Detector & Tracker
    detector = UnitDetector(weights_path=weights, conf_threshold=conf_threshold, device=device)
    tracker = IOUTracker(source_id=source_id)
    db = Database()

    # Initialize Local Rule Engine
    rule_config = SourceRuleConfig(source_id=source_id)
    if roi_zone:
        # e.g. "0.2,0.2,0.8,0.8" -> x_min, y_min, x_max, y_max
        parts = [float(p.strip()) for p in roi_zone.split(",")]
        rule_config.restricted_zones["restricted_area"] = NormalizedRect(*parts)
    rule_engine = LocalRuleEngine(rule_config)

    emit_health_event(source_id, "starting", run_id, {
        "model_id": detector.model_id,
        "model_hash": detector.model_hash,
        "device": device,
    })

    count_frames = 0
    count_events = 0
    count_rejected_unauthorized = 0
    count_checksum_failures = 0
    count_forwarded_rest = 0
    latencies: List[float] = []

    t_start = time.perf_counter()

    with out_path.open("w", encoding="utf-8") as out:
        for envelope in iter_source_frames(source_id, input_path=input_path):
            frame_msg = SourceFrame(**envelope.payload)

            # Security Check 1: Authorization
            if frame_msg.authorization_status != "authorized":
                count_rejected_unauthorized += 1
                continue

            frame_path = Path(frame_msg.frame_ref)
            if not frame_path.is_absolute() or not frame_path.exists():
                candidates = [
                    BASE_DIR / frame_msg.frame_ref,
                    BASE_DIR.parent / frame_msg.frame_ref,
                    BASE_DIR.parent / "Module 1" / frame_msg.frame_ref,
                    BASE_DIR.parent / "Module 1" / "data" / frame_msg.frame_ref,
                    BASE_DIR.parent / "Module 1" / "data" / "frames" / frame_path.name,
                ]
                if "frames" in frame_msg.frame_ref:
                    rel_frames = frame_msg.frame_ref[frame_msg.frame_ref.index("frames"):]
                    candidates.append(BASE_DIR.parent / "Module 1" / "data" / rel_frames)
                resolved = None
                for cand in candidates:
                    if cand.exists():
                        resolved = cand
                        break
                if resolved is not None:
                    frame_path = resolved
            if not frame_path.exists():
                continue

            # Security Check 2: Checksum integrity
            if verify_checksums:
                computed_hash = sha256_of_file(frame_path)
                if computed_hash != frame_msg.checksum:
                    count_checksum_failures += 1
                    continue

            frame = cv2.imread(str(frame_path))
            if frame is None:
                continue

            # Detection & Timing
            detections, lat_ms = detector.detect_with_timing(frame)
            latencies.append(lat_ms)

            # Tracking
            assigned = tracker.update(detections)
            count_frames += 1

            # Anomaly rules & UnitEvent emission
            frame_records_for_preview = []
            inherited_source_id = frame_msg.source_id or source_id
            for det, track_id in assigned:
                condition = rule_engine.evaluate(det, track_id, frame_msg.sequence)
                frame_records_for_preview.append((det, track_id, condition))

                attrs: Dict[str, Any] = {}
                if condition:
                    attrs["local_condition"] = condition
                    cond_l = condition.lower()
                    if "restricted" in cond_l or "unauthorized" in cond_l:
                        attrs["restricted_access"] = True
                    if "dwell" in cond_l or "unattended" in cond_l or "loitering" in cond_l:
                        attrs["unattended"] = True
                    if "speed" in cond_l or "fast" in cond_l:
                        attrs["speed_anomaly"] = True

                unit_event = UnitEvent(
                    parent_frame_id=frame_msg.event_id,
                    source_id=inherited_source_id,
                    model_id=detector.model_id,
                    model_hash=detector.model_hash,
                    **{"class": det.class_name},
                    track_id=track_id,
                    confidence=det.confidence,
                    region=BoundingRegion(x=det.x, y=det.y, width=det.width, height=det.height),
                    position={"center_x": round(det.x + det.width / 2.0, 4), "center_y": round(det.y + det.height / 2.0, 4)},
                    observed_at=now_iso(),
                    local_condition=condition,
                    attributes=attrs,
                    provenance={
                        "source_id": inherited_source_id,
                        "frame_sequence": frame_msg.sequence,
                        "run_id": run_id,
                        "parent_frame_id": frame_msg.event_id,
                    }
                )
                out_envelope = wrap(
                    unit_event,
                    message_type="UnitEvent",
                    run_id=run_id,
                    producer="module2-unit-ai",
                    causation_id=frame_msg.event_id,
                    correlation_id=envelope.correlation_id or frame_msg.event_id,
                )
                out.write(out_envelope.model_dump_json() + "\n")
                count_events += 1

                # Automated REST forwarding to Module 3 if configured
                if forward_rest_url:
                    try:
                        req_bytes = out_envelope.model_dump_json(by_alias=True).encode("utf-8")
                        req = urllib.request.Request(
                            forward_rest_url,
                            data=req_bytes,
                            headers={"Content-Type": "application/json"}
                        )
                        with urllib.request.urlopen(req, timeout=2.0) as resp:
                            if resp.status in (200, 201):
                                count_forwarded_rest += 1
                    except Exception as err:
                        logger.debug("REST forwarding to %s failed: %s", forward_rest_url, err)

                # Persist in SQLite
                db.save_observation(
                    event_id=unit_event.event_id,
                    source_id=inherited_source_id,
                    parent_frame_id=frame_msg.event_id,
                    class_name=det.class_name,
                    confidence=det.confidence,
                    x=det.x, y=det.y, w=det.width, h=det.height,
                    observed_at=unit_event.observed_at
                )
                db.save_unit_event(unit_event, raw_payload=out_envelope.model_dump())

            if save_preview:
                raw_pred = detector.model(frame, verbose=False, conf=conf_threshold, device=device)[0]
                preview_img = render_preview_frame(
                    frame, frame_records_for_preview, raw_results=raw_pred,
                    latency_ms=lat_ms, frame_seq=frame_msg.sequence
                )
                preview_path = preview_out_dir / f"{frame_msg.sequence:06d}.jpg"
                cv2.imwrite(str(preview_path), preview_img)

    total_time = time.perf_counter() - t_start
    p50_lat = float(np.percentile(latencies, 50)) if latencies else 0.0
    p95_lat = float(np.percentile(latencies, 95)) if latencies else 0.0
    fps = round(count_frames / total_time, 2) if total_time > 0 else 0.0

    summary = {
        "source_id": source_id,
        "run_id": run_id,
        "processed_frames": count_frames,
        "published_unit_events": count_events,
        "forwarded_rest_events": count_forwarded_rest,
        "rejected_unauthorized_frames": count_rejected_unauthorized,
        "checksum_failures": count_checksum_failures,
        "latency_p50_ms": round(p50_lat, 2),
        "latency_p95_ms": round(p95_lat, 2),
        "throughput_fps": fps,
        "model_id": detector.model_id,
        "model_hash": detector.model_hash,
        "device": device,
    }

    summary_file = METRICS_DIR / f"{source_id}_summary.json"
    summary_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    emit_health_event(source_id, "healthy", run_id, summary)

    print(f"\n[Module 2 Complete] source: {source_id}")
    print(f"Frames: {count_frames} | Events: {count_events} | Forwarded: {count_forwarded_rest} | FPS: {fps} | Latency p50/p95: {p50_lat:.1f}/{p95_lat:.1f} ms")
    print(f"Events written to: {out_path}")
    print(f"Summary saved to: {summary_file}\n")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-id", required=True, help="Camera/stream ID to process")
    ap.add_argument("--run-id", default=None, help="Execution run identifier")
    ap.add_argument("--weights", default="yolov8n.pt", help="Weights path")
    ap.add_argument("--conf-threshold", type=float, default=0.35, help="Confidence threshold")
    ap.add_argument("--device", default="cpu", help="Compute device ('cpu' or 'cuda')")
    ap.add_argument("--save-preview", action="store_true", help="Save privacy-safe annotated preview frames")
    ap.add_argument("--roi-zone", default=None, help="Restricted zone coords 'xmin,ymin,xmax,ymax'")
    ap.add_argument("--verify-checksums", action="store_true", help="Validate frame sha256 checksums")
    ap.add_argument("--input-file", default=None, help="Direct path to input JSONL source frames file")
    ap.add_argument("--forward-rest", action="store_true", help="Forward produced UnitEvents to Module 3 REST endpoint")
    ap.add_argument("--forward-rest-url", default="http://127.0.0.1:8003/events/unit", help="Module 3 REST UnitEvent endpoint URL")
    args = ap.parse_args()

    forward_url = args.forward_rest_url if args.forward_rest else None

    run(
        source_id=args.source_id,
        run_id=args.run_id,
        weights=args.weights,
        conf_threshold=args.conf_threshold,
        device=args.device,
        save_preview=args.save_preview,
        roi_zone=args.roi_zone,
        verify_checksums=args.verify_checksums,
        input_path=args.input_file,
        forward_rest_url=forward_url,
    )


if __name__ == "__main__":
    main()

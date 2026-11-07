"""Module 2: Live Event Consumer & Multi-Camera Unit AI Engine.

Consumes SourceFrame events from Module 1 over NATS JetStream ('hev.v1.source.frame'),
validates contracts, executes real-time YOLOv8n object detection and independent ByteTrack
tracking per camera source, persists observations/tracks to SQLite, generates standard
UnitEvents, publishes to NATS JetStream ('hev.v1.unit.event'), and provides live
annotated visual feeds for the Module 5 C2 Dashboard.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.request
import uuid

import cv2
import numpy as np

from database import Database
from detector import Detection, UnitDetector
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
from tracker import ByteTracker, TrackedObject

logger = logging.getLogger("module2.live_consumer")

BASE_DIR = Path(__file__).resolve().parent
def _detect_nats_url() -> str:
    env_url = os.environ.get("MODULE6_NATS_URL") or os.environ.get("NATS_URL")
    if env_url:
        return env_url
    import socket
    try:
        with socket.create_connection(("nats", 4222), timeout=0.2):
            return "nats://nats:4222"
    except Exception:
        pass
    return "nats://127.0.0.1:4222"


def _detect_module1_url() -> str:
    env_url = os.environ.get("MODULE1_URL")
    if env_url:
        return env_url
    import socket
    try:
        with socket.create_connection(("module1", 8001), timeout=0.2):
            return "http://module1:8001"
    except Exception:
        pass
    return "http://127.0.0.1:8001"


DEFAULT_NATS_URL = _detect_nats_url()
DEFAULT_STREAM_NAME = os.environ.get("MODULE6_STREAM_NAME", "hev_stream")
MODULE1_BASE_URL = _detect_module1_url()


def _find_workspace_root() -> Path:
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and Path(env_root).exists():
        return Path(env_root)
    # Check parent directories
    current = BASE_DIR
    for p in [current, current.parent, current.parent.parent]:
        if (p / "Module 1").exists() and (p / "Module 2").exists():
            return p
    return BASE_DIR.parent


WORKSPACE_ROOT = _find_workspace_root()


@dataclass
class CameraSourceState:
    """Live state, kinematics, and telemetry for an active camera source."""

    source_id: str
    tracker: ByteTracker
    last_sequence: int = 0
    last_seen: Optional[str] = None
    last_seen_time: float = 0.0
    total_frames_processed: int = 0
    total_detections: int = 0
    fps: float = 0.0
    timestamps: deque = field(default_factory=lambda: deque(maxlen=30))
    latencies_ms: deque = field(default_factory=lambda: deque(maxlen=100))
    active_tracks: List[TrackedObject] = field(default_factory=list)
    latest_annotated_jpeg: Optional[bytes] = None
    latest_result: Dict[str, Any] = field(default_factory=dict)
    recent_events: deque = field(default_factory=lambda: deque(maxlen=50))
    is_streaming: bool = False

    def get_status(self) -> str:
        """Computes human-readable operational status."""
        if self.total_frames_processed == 0 and not self.is_streaming:
            return "no_frames_yet"
        elapsed = time.time() - self.last_seen_time
        if elapsed <= 3.5:
            return "connected_and_processing"
        elif elapsed <= 12.0:
            return "connected_delayed"
        else:
            return "disconnected"


class LiveEventConsumer:
    """Asynchronous Multi-Camera Live Event Consumer & AI Pipeline for Module 2."""

    def __init__(
        self,
        detector: Optional[UnitDetector] = None,
        db: Optional[Database] = None,
        nats_url: Optional[str] = None,
        stream_name: str = DEFAULT_STREAM_NAME,
        conf_threshold: float = 0.35,
        verify_checksums: bool = False,
    ):
        self.detector = detector or UnitDetector(conf_threshold=conf_threshold, device="cpu")
        self.db = db or Database()
        self.nats_url = nats_url or DEFAULT_NATS_URL
        self.stream_name = stream_name
        self.conf_threshold = conf_threshold
        self.verify_checksums = verify_checksums

        # Independent trackers and telemetry per camera source
        self.sources: Dict[str, CameraSourceState] = {}
        self._lock = asyncio.Lock()

        # Deduplication cache for event_ids
        self._seen_event_ids: deque = deque(maxlen=5000)
        self._seen_set: Set[str] = set()

        # Telemetry
        self.total_received: int = 0
        self.total_processed: int = 0
        self.total_rejected_unauthorized: int = 0
        self.total_checksum_failures: int = 0
        self.total_duplicate_frames: int = 0
        self.total_out_of_order_frames: int = 0
        self.total_dropped_frames: int = 0
        self.total_published_events: int = 0
        self.total_publish_failures: int = 0
        self.last_received_iso: Optional[str] = None
        self.last_published_iso: Optional[str] = None
        self.recent_detections: deque = deque(maxlen=200)
        self.latest_unit_event_payload: Optional[Dict[str, Any]] = None
        self.latest_unit_event_envelope: Optional[Dict[str, Any]] = None

        # Module 3 telemetry cache
        self._m3_last_check: float = 0.0
        self._m3_reachable: bool = False
        self._m3_status: str = "UNKNOWN"
        self._m3_events_processed: int = 0
        self._m3_active_alerts: int = 0
        self._m3_checked_at: Optional[str] = None

        self.global_latencies_ms: deque = deque(maxlen=200)
        self.start_time = time.time()

        # NATS client state
        self._nc = None
        self._js = None
        self._sub = None
        self._is_running = False
        self._worker_task: Optional[asyncio.Task] = None
        self._reconnect_task: Optional[asyncio.Task] = None
        self.is_nats_connected: bool = False

        # In-memory bounded frame queue for processing
        self._frame_queue: asyncio.Queue = asyncio.Queue(maxsize=16)

        # Pre-generate standby placeholder JPEG
        self._placeholder_jpeg = self._create_placeholder_frame("STANDBY: AWAITING STREAM")

    def _get_or_create_source(self, source_id: str) -> CameraSourceState:
        if source_id not in self.sources:
            tracker = ByteTracker(source_id=source_id)
            self.sources[source_id] = CameraSourceState(
                source_id=source_id,
                tracker=tracker,
            )
            logger.info("Initialized independent ByteTracker for source '%s'", source_id)
        return self.sources[source_id]

    # --------------------------------------------------------------------------
    # Lifecycle Management
    # --------------------------------------------------------------------------

    async def start(self) -> None:
        """Starts the background NATS subscriber and inference worker."""
        if self._is_running:
            return
        self._is_running = True
        logger.info("Starting Module 2 Live Event Consumer (NATS: %s)...", self.nats_url)

        # Start inference worker task
        self._worker_task = asyncio.create_task(self._inference_worker(), name="m2_inference_worker")

        # Start NATS connection/reconnection loop
        self._reconnect_task = asyncio.create_task(self._nats_supervisor(), name="m2_nats_supervisor")

    async def stop(self) -> None:
        """Stops the live consumer, unsubscribes, and closes connections."""
        self._is_running = False
        if self._reconnect_task:
            self._reconnect_task.cancel()
        if self._worker_task:
            self._worker_task.cancel()

        try:
            if self._sub:
                await self._sub.unsubscribe()
        except Exception:
            pass

        try:
            if self._nc and not self._nc.is_closed:
                await self._nc.drain()
                await self._nc.close()
        except Exception:
            pass

        self.is_nats_connected = False
        logger.info("Module 2 Live Event Consumer stopped cleanly.")

    # --------------------------------------------------------------------------
    # NATS Connection Supervisor
    # --------------------------------------------------------------------------

    async def _nats_supervisor(self) -> None:
        """Supervises NATS connection and auto-reconnects with exponential backoff."""
        backoff = 1.0
        while self._is_running:
            try:
                if not self.is_nats_connected:
                    await self._connect_and_subscribe()
                    backoff = 1.0
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.is_nats_connected = False
                logger.debug("NATS connection attempt failed (%s). Retrying in %.1fs...", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 1.5, 10.0)
                continue

            await asyncio.sleep(2.0)

    async def _connect_and_subscribe(self) -> None:
        """Connects to NATS JetStream and subscribes to SourceFrame events."""
        import nats

        self._nc = await nats.connect(
            self.nats_url,
            connect_timeout=2.0,
            max_reconnect_attempts=-1,
            reconnect_time_wait=2.0,
            name="module2_unit_ai",
        )
        self._js = self._nc.jetstream()

        # Ensure JetStream stream exists or bind to existing
        try:
            await self._js.add_stream(
                name=self.stream_name,
                subjects=["hev.v1.>"],
            )
        except Exception:
            pass  # Stream may already exist

        # Create or bind push subscription
        async def on_message(msg):
            try:
                await self._handle_nats_message(msg)
            except Exception as e:
                logger.error("Error processing NATS SourceFrame message: %s", e)
                try:
                    await msg.ack()
                except Exception:
                    pass

        try:
            self._sub = await self._js.subscribe(
                "hev.v1.source.frame",
                durable="module2_unit_ai_processor",
                cb=on_message,
            )
        except Exception:
            # Fallback to direct subject subscription if JetStream stream binding fails
            self._sub = await self._nc.subscribe("hev.v1.source.frame", cb=on_message)

        self.is_nats_connected = True
        logger.info("Connected to NATS bus and subscribed to 'hev.v1.source.frame'")

    async def _handle_nats_message(self, msg) -> None:
        """Receives, validates, and queues SourceFrame messages."""
        self.total_received += 1
        self.last_received_iso = now_iso()
        raw_data = json.loads(msg.data.decode("utf-8"))

        # Unwrap CommonMessageEnvelope if wrapped
        if "payload" in raw_data and isinstance(raw_data["payload"], dict):
            payload = raw_data["payload"]
        else:
            payload = raw_data

        event_id = str(payload.get("event_id", ""))
        source_id = str(payload.get("source_id", "camera-unknown"))
        seq = int(payload.get("sequence", 0))

        # Check sequence order against known source state
        state = self.sources.get(source_id)
        if state and seq < state.last_sequence and state.last_sequence > 0:
            self.total_out_of_order_frames += 1

        # 1. Deduplication
        if event_id in self._seen_set:
            self.total_duplicate_frames += 1
            await msg.ack()
            return
        self._record_seen_event(event_id)

        # 2. Authorization Check
        auth_status = str(payload.get("authorization_status", "authorized")).lower()
        if auth_status != "authorized":
            self.total_rejected_unauthorized += 1
            logger.warning("Rejected unauthorized frame event '%s' from source '%s'", event_id, source_id)
            await msg.ack()
            return

        # 3. Checksum Format Validation
        checksum = str(payload.get("checksum", ""))
        if checksum and not checksum.startswith("sha256:"):
            self.total_checksum_failures += 1
            logger.warning("Rejected malformed checksum '%s' on event '%s'", checksum, event_id)
            await msg.ack()
            return

        # 4. Enqueue for processing with controlled backpressure
        try:
            self._frame_queue.put_nowait({
                "payload": payload,
                "msg": msg,
            })
        except asyncio.QueueFull:
            # Drop older frame to avoid lagging behind live stream
            try:
                dropped = self._frame_queue.get_nowait()
                if "msg" in dropped and dropped["msg"]:
                    try:
                        await dropped["msg"].ack()
                    except Exception:
                        pass
                self.total_dropped_frames += 1
            except asyncio.QueueEmpty:
                pass
            self._frame_queue.put_nowait({
                "payload": payload,
                "msg": msg,
            })

    def _record_seen_event(self, event_id: str) -> None:
        if not event_id:
            return
        if len(self._seen_event_ids) >= 5000:
            oldest = self._seen_event_ids.popleft()
            self._seen_set.discard(oldest)
        self._seen_event_ids.append(event_id)
        self._seen_set.add(event_id)

    # --------------------------------------------------------------------------
    # Inference Worker & AI Pipeline
    # --------------------------------------------------------------------------

    async def _inference_worker(self) -> None:
        """Background worker executing CPU inference and ByteTrack tracking."""
        while self._is_running:
            try:
                item = await self._frame_queue.get()
                payload = item["payload"]
                msg = item.get("msg")

                try:
                    await self._process_source_frame_payload(payload)
                finally:
                    if msg:
                        try:
                            await msg.ack()
                        except Exception:
                            pass
                    self._frame_queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Error in inference worker: %s", exc, exc_info=True)
                await asyncio.sleep(0.05)

    async def _process_source_frame_payload(self, payload: dict) -> dict:
        """Core execution of frame loading, YOLOv8n inference, ByteTrack, and publication."""
        t_start = time.perf_counter()
        source_id = str(payload.get("source_id", "default-cam"))
        event_id = str(payload.get("event_id", new_id()))
        sequence = int(payload.get("sequence", 0))
        captured_at = str(payload.get("captured_at", now_iso()))
        frame_ref = str(payload.get("frame_ref", ""))

        state = self._get_or_create_source(source_id)

        # 1. Resolve Frame Image Bytes
        frame_bytes = await self._resolve_frame_bytes(payload, frame_ref, source_id, sequence)
        if not frame_bytes:
            logger.warning("Could not resolve frame bytes for %s (seq: %d)", source_id, sequence)
            return {"status": "error", "reason": "frame_unresolved"}

        # 2. Decode Image Frame (in thread)
        frame = await asyncio.to_thread(self._decode_image, frame_bytes)
        if frame is None:
            logger.warning("Failed to decode image frame for %s (seq: %d)", source_id, sequence)
            return {"status": "error", "reason": "decode_failed"}

        h, w = frame.shape[:2]

        # 3. Object Detection with YOLOv8n (CPU inference offloaded to worker thread)
        raw_dets, inf_ms = await asyncio.to_thread(
            self.detector.detect_with_timing,
            frame,
            filter_approved=True,
            conf_threshold=self.conf_threshold,
        )

        # 4. Multi-Object Tracking with ByteTrack (Stateful per source_id)
        # Convert raw detections into Detection objects for tracker
        detection_objs = []
        for d in raw_dets:
            if isinstance(d, Detection):
                detection_objs.append(d)
            else:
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

        tracked_objs: List[TrackedObject] = await asyncio.to_thread(
            state.tracker.update,
            detection_objs,
            frame_idx=sequence,
            timestamp=captured_at,
        )

        # 5. Render Visualization Preview Frame with Bounding Boxes & HUD
        annotated_frame = await asyncio.to_thread(
            self._render_visualization,
            frame.copy(),
            tracked_objs,
            source_id,
            sequence,
            inf_ms,
        )

        # Encode annotated frame to JPEG bytes
        annotated_jpeg = await asyncio.to_thread(
            self._encode_jpeg,
            annotated_frame,
            quality=80,
        )

        # 6. Generate UnitEvents, persist to SQLite, and publish to NATS
        emitted_events = []
        for tr in tracked_objs:
            ue = UnitEvent(
                parent_frame_id=event_id,
                source_id=source_id,
                model_id=self.detector.model_id,
                model_hash=self.detector.model_hash,
                **{"class": tr.class_name},
                track_id=tr.track_id,
                confidence=round(tr.confidence, 4),
                region=BoundingRegion(
                    x=round(tr.x, 4),
                    y=round(tr.y, 4),
                    width=round(tr.width, 4),
                    height=round(tr.height, 4),
                ),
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
                    "sequence": sequence,
                    "parent_frame_id": event_id,
                    "model_id": self.detector.model_id,
                },
            )

            # Persist to database in thread
            await asyncio.to_thread(self._persist_event, ue, tr, source_id, event_id)

            # Publish to NATS JetStream (hev.v1.unit.event)
            await self._publish_unit_event(ue)

            emitted_events.append(ue.model_dump(by_alias=True))
            self.total_published_events += 1

            # Record detection in recent detections buffer for dashboard
            self.recent_detections.appendleft({
                "event_id": ue.event_id,
                "parent_frame_id": event_id,
                "source_id": source_id,
                "sequence": sequence,
                "class_name": tr.class_name,
                "confidence": round(tr.confidence, 4),
                "track_id": tr.track_id,
                "bbox": {
                    "x": round(tr.x, 4),
                    "y": round(tr.y, 4),
                    "width": round(tr.width, 4),
                    "height": round(tr.height, 4),
                },
                "position": {
                    "center_x": round(tr.center_x, 4),
                    "center_y": round(tr.center_y, 4),
                },
                "velocity": round(tr.velocity_mag, 4),
                "direction": round(tr.direction, 2),
                "vx": round(tr.vx, 4),
                "vy": round(tr.vy, 4),
                "ax": round(tr.ax, 4),
                "ay": round(tr.ay, 4),
                "acceleration_mag": round(tr.acceleration_mag, 4),
                "duration_seconds": round(tr.duration_seconds, 3),
                "dwell_seconds": round(tr.dwell_seconds, 3),
                "is_stationary": tr.is_stationary,
                "hits": tr.hits,
                "misses": tr.misses,
                "inference_latency_ms": round(inf_ms, 2),
                "timestamp": captured_at,
            })

        total_lat_ms = (time.perf_counter() - t_start) * 1000.0

        # 7. Update Telemetry and Source State
        now_t = time.time()
        state.last_sequence = sequence
        state.last_seen = captured_at
        state.last_seen_time = now_t
        state.total_frames_processed += 1
        state.total_detections += len(detection_objs)
        state.active_tracks = tracked_objs
        state.latest_annotated_jpeg = annotated_jpeg
        state.is_streaming = True

        state.timestamps.append(now_t)
        moving_fps = self._calc_rolling_fps(state.timestamps, now_t, window=3.0)
        state.fps = moving_fps

        state.latencies_ms.append(inf_ms)
        self.global_latencies_ms.append(inf_ms)

        result_summary = {
            "source_id": source_id,
            "sequence": sequence,
            "captured_at": captured_at,
            "processed_at": now_iso(),
            "inference_latency_ms": round(inf_ms, 2),
            "total_latency_ms": round(total_lat_ms, 2),
            "detections_count": len(detection_objs),
            "active_tracks_count": len(tracked_objs),
            "unit_events_emitted": len(emitted_events),
            "tracks": [t.to_dict() for t in tracked_objs],
        }
        state.latest_result = result_summary
        state.recent_events.append(result_summary)

        self.total_processed += 1
        return result_summary

    # --------------------------------------------------------------------------
    # Direct Ingestion / Webcam Endpoint Integration
    # --------------------------------------------------------------------------

    async def process_frame_direct(
        self,
        source_id: str,
        frame_bytes: bytes,
        sequence: Optional[int] = None,
        captured_at: Optional[str] = None,
        conf_threshold: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Direct frame processing invoked by HTTP endpoints (e.g. laptop webcam)."""
        state = self._get_or_create_source(source_id)
        seq = sequence if sequence is not None else state.last_sequence + 1
        cap_time = captured_at or now_iso()
        event_id = str(uuid.uuid4())

        payload = {
            "event_id": event_id,
            "source_id": source_id,
            "sequence": seq,
            "captured_at": cap_time,
            "received_at": now_iso(),
            "authorization_status": "authorized",
            "checksum": f"sha256:{hashlib.sha256(frame_bytes).hexdigest()}",
            "_direct_bytes": frame_bytes,
        }

        return await self._process_source_frame_payload(payload)

    # --------------------------------------------------------------------------
    # Helper Methods
    # --------------------------------------------------------------------------

    def _persist_event(self, ue: UnitEvent, tr: TrackedObject, source_id: str, event_id: str) -> None:
        """Persists observation, track, and UnitEvent in SQLite."""
        self.db.save_observation(
            event_id=ue.event_id,
            source_id=source_id,
            parent_frame_id=event_id,
            class_name=tr.class_name,
            confidence=tr.confidence,
            x=tr.x,
            y=tr.y,
            w=tr.width,
            h=tr.height,
            observed_at=ue.observed_at,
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

    async def _publish_unit_event(self, ue: UnitEvent) -> None:
        """Publishes standard UnitEvent over NATS JetStream (hev.v1.unit.event)."""
        parent_corr = getattr(ue, "parent_frame_id", None) or ue.event_id
        env = wrap(
            payload=ue,
            message_type="UnitEvent",
            run_id="run-live-unit-ai",
            producer="Module 2",
            correlation_id=parent_corr,
            causation_id=parent_corr,
        )
        self.latest_unit_event_payload = ue.model_dump(by_alias=True)
        self.latest_unit_event_envelope = env.model_dump(mode="json")
        self.last_published_iso = now_iso()

        if not self.is_nats_connected or not self._nc or self._nc.is_closed:
            return

        data = json.dumps(env.model_dump(mode="json"), separators=(",", ":")).encode("utf-8")

        try:
            if self._js:
                await self._js.publish("hev.v1.unit.event", data)
            else:
                await self._nc.publish("hev.v1.unit.event", data)
        except Exception as exc:
            self.total_publish_failures += 1
            logger.debug("Failed publishing UnitEvent to NATS: %s", exc)

    async def _resolve_frame_bytes(
        self, payload: dict, frame_ref: str, source_id: str, sequence: int
    ) -> Optional[bytes]:
        """Resolves frame bytes from memory, local filesystem, or Module 1 HTTP endpoint."""
        # 1. Direct in-memory bytes
        if "_direct_bytes" in payload:
            return payload["_direct_bytes"]

        # 2. Embedded base64
        if "image_base64" in payload or "frame_base64" in payload:
            b64_str = payload.get("image_base64") or payload.get("frame_base64", "")
            if "," in b64_str:
                b64_str = b64_str.split(",", 1)[1]
            import base64
            try:
                return base64.b64decode(b64_str)
            except Exception:
                pass

        # 3. Local filesystem candidates
        if frame_ref or source_id:
            normalized_ref = str(frame_ref).replace("\\", "/").strip("/")
            if normalized_ref.startswith("data/"):
                rel_ref = normalized_ref[len("data/"):]
            else:
                rel_ref = normalized_ref

            candidates = [
                Path(frame_ref) if frame_ref else None,
                (WORKSPACE_ROOT / "Module 1" / frame_ref) if frame_ref else None,
                (WORKSPACE_ROOT / "Module 2" / frame_ref) if frame_ref else None,
                (WORKSPACE_ROOT / frame_ref) if frame_ref else None,
                Path("/app/module1_data") / rel_ref if rel_ref else None,
                Path("/app/module1_data/frames") / source_id / f"{sequence:06d}.jpg",
                Path("/app/data") / rel_ref if rel_ref else None,
                BASE_DIR / "data" / "frames" / source_id / f"{sequence:06d}.jpg",
            ]
            for cand in candidates:
                if cand and cand.is_file():
                    return cand.read_bytes()

        # 4. HTTP/HTTPS Fetch from Module 1
        url_candidates = [
            f"{MODULE1_BASE_URL}/frame/{source_id}/{sequence}",
            f"{MODULE1_BASE_URL}/frame/latest/{source_id}",
            f"http://module1:8001/frame/{source_id}/{sequence}",
            f"http://module1:8001/frame/latest/{source_id}",
            f"https://module1:8443/frame/{source_id}/{sequence}",
            f"https://module1:8443/frame/latest/{source_id}",
            f"http://127.0.0.1:8001/frame/{source_id}/{sequence}",
            f"http://127.0.0.1:8001/frame/latest/{source_id}",
            f"https://127.0.0.1:8443/frame/{source_id}/{sequence}",
            f"https://127.0.0.1:8443/frame/latest/{source_id}",
        ]
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        for url in url_candidates:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Module2-LiveConsumer"})
                with urllib.request.urlopen(req, timeout=1.0, context=ssl_ctx) as resp:
                    if resp.status == 200:
                        return resp.read()
            except Exception:
                continue

        return None

    @staticmethod
    def _decode_image(frame_bytes: bytes) -> Optional[np.ndarray]:
        nparr = np.frombuffer(frame_bytes, np.uint8)
        return cv2.imdecode(nparr, cv2.IMREAD_COLOR)

    @staticmethod
    def _encode_jpeg(frame: np.ndarray, quality: int = 80) -> bytes:
        success, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return buf.tobytes() if success else b""

    @staticmethod
    def _calc_rolling_fps(timestamps: deque, now_t: float, window: float = 3.0) -> float:
        valid = [t for t in timestamps if now_t - t <= window]
        return round(len(valid) / window, 1) if valid else 0.0

    def _render_visualization(
        self,
        frame: np.ndarray,
        tracked_objs: List[TrackedObject],
        source_id: str,
        sequence: int,
        inf_ms: float,
    ) -> np.ndarray:
        """Renders bounding boxes, ByteTrack IDs, kinematics, and HUD overlay."""
        h, w = frame.shape[:2]

        # 1. Top HUD Bar
        hud_h = 32
        cv2.rectangle(frame, (0, 0), (w, hud_h), (17, 24, 39), -1)
        cv2.line(frame, (0, hud_h), (w, hud_h), (55, 65, 81), 1)

        hud_text = f"CAM: {source_id} | SEQ: #{sequence:05d} | INF: {inf_ms:.1f}ms | TRACKS: {len(tracked_objs)}"
        cv2.putText(
            frame,
            hud_text,
            (10, 21),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (6, 182, 212),  # Cyan
            1,
            cv2.LINE_AA,
        )

        # 2. Draw each tracked entity
        for obj in tracked_objs:
            det = obj.detection
            cls_name = det.class_name if det else obj.class_name
            conf = det.confidence if det else obj.confidence

            # Privacy filter: blur if person class
            if cls_name == "person":
                x1 = max(0, int(obj.x * w))
                y1 = max(hud_h, int(obj.y * h))
                x2 = min(w, int((obj.x + obj.width) * w))
                y2 = min(h, int((obj.y + obj.height) * h))
                if x2 > x1 and y2 > y1:
                    roi = frame[y1:y2, x1:x2]
                    blurred = cv2.GaussianBlur(roi, (25, 25), 30)
                    frame[y1:y2, x1:x2] = blurred
                    cv2.putText(
                        frame,
                        "[PRIVACY BLURRED]",
                        (x1 + 4, y1 + 18),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.45,
                        (0, 0, 255),
                        1,
                    )
                continue

            # Standard detection box
            x1 = int(obj.x * w)
            y1 = max(hud_h, int(obj.y * h))
            x2 = int((obj.x + obj.width) * w)
            y2 = int((obj.y + obj.height) * h)

            # Emerald green bounding box
            color = (0, 220, 100)
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

            # Badge with class, track_id, conf, and kinematics
            track_num = obj.track_id.split("-")[-1] if "-" in obj.track_id else obj.track_id
            label = f"{cls_name} #{track_num} ({conf:.2f})"
            if obj.velocity_mag > 0.005:
                label += f" | {obj.velocity_mag:.2f}v {int(obj.direction)}deg"
            elif obj.dwell_seconds >= 1.0:
                label += f" | DWELL {int(obj.dwell_seconds)}s"

            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)
            badge_y1 = max(hud_h, y1 - th - 5)
            badge_y2 = max(hud_h + th + 5, y1)
            cv2.rectangle(frame, (x1, badge_y1), (x1 + tw + 6, badge_y2), color, -1)
            cv2.putText(
                frame,
                label,
                (x1 + 3, badge_y2 - 3),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.42,
                (10, 14, 23),  # Dark text
                1,
                cv2.LINE_AA,
            )

        return frame

    def _create_placeholder_frame(self, text: str) -> bytes:
        """Generates a styled 640x360 placeholder image when no stream is active."""
        img = np.zeros((360, 640, 3), dtype=np.uint8)
        img[:] = (17, 24, 39)  # Dark slate

        cv2.rectangle(img, (20, 20), (620, 340), (55, 65, 81), 1)

        # Center text
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.65, 2)
        tx = (640 - tw) // 2
        ty = (360 + th) // 2 - 10
        cv2.putText(img, text, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (6, 182, 212), 2, cv2.LINE_AA)

        subtext = "Module 2 Unit AI | YOLOv8n + ByteTrack"
        (stw, _), _ = cv2.getTextSize(subtext, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        cv2.putText(img, subtext, ((640 - stw) // 2, ty + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (156, 163, 175), 1, cv2.LINE_AA)

        return self._encode_jpeg(img, quality=80)

    # --------------------------------------------------------------------------
    # Public Telemetry & API Query Methods
    # --------------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        """Returns overall live consumer status and health."""
        active_count = sum(1 for s in self.sources.values() if s.get_status() == "connected_and_processing")
        return {
            "service_id": "module2-unit-ai",
            "consumer_status": "running" if self._is_running else "stopped",
            "nats_connected": self.is_nats_connected,
            "nats_url": self.nats_url,
            "total_frames_received": self.total_received,
            "total_frames_processed": self.total_processed,
            "total_dropped_frames": self.total_dropped_frames,
            "total_unit_events_published": self.total_published_events,
            "rejected_unauthorized": self.total_rejected_unauthorized,
            "checksum_failures": self.total_checksum_failures,
            "active_sources_count": active_count,
            "total_known_sources": len(self.sources),
            "uptime_seconds": round(time.time() - self.start_time, 1),
            "model_id": self.detector.model_id,
        }

    def get_sources(self) -> Dict[str, Any]:
        """Returns all discovered and active camera sources with metrics."""
        result = {}
        # Include pre-registered sources if empty
        known_ids = set(self.sources.keys()).union({"laptop-webcam-01", "phone-cam-01", "phone-cam-02"})
        for s_id in known_ids:
            state = self.sources.get(s_id)
            if state:
                avg_lat = round(float(np.mean(state.latencies_ms)), 2) if state.latencies_ms else 0.0
                result[s_id] = {
                    "source_id": s_id,
                    "status": state.get_status(),
                    "fps": state.fps,
                    "last_sequence": state.last_sequence,
                    "last_seen": state.last_seen,
                    "active_tracks_count": len(state.active_tracks),
                    "total_detections": state.total_detections,
                    "total_frames": state.total_frames_processed,
                    "avg_inference_ms": avg_lat,
                    "has_frame": state.latest_annotated_jpeg is not None,
                }
            else:
                result[s_id] = {
                    "source_id": s_id,
                    "status": "no_frames_yet",
                    "fps": 0.0,
                    "last_sequence": 0,
                    "last_seen": None,
                    "active_tracks_count": 0,
                    "total_detections": 0,
                    "total_frames": 0,
                    "avg_inference_ms": 0.0,
                    "has_frame": False,
                }
        return result

    def get_results(self, source_id: str) -> Dict[str, Any]:
        """Returns the latest detection and tracking result for a specific source."""
        state = self.sources.get(source_id)
        if not state:
            return {
                "source_id": source_id,
                "status": "source_not_found",
                "tracks": [],
                "detections_count": 0,
                "active_tracks_count": 0,
            }
        return state.latest_result or {
            "source_id": source_id,
            "status": state.get_status(),
            "tracks": [],
            "detections_count": 0,
            "active_tracks_count": 0,
        }

    def get_metrics(self) -> Dict[str, Any]:
        """Returns latency percentiles (p50, p95), FPS, and queue telemetry."""
        lats = list(self.global_latencies_ms)
        if lats:
            p50 = round(float(np.percentile(lats, 50)), 2)
            p95 = round(float(np.percentile(lats, 95)), 2)
            avg = round(float(np.mean(lats)), 2)
        else:
            p50, p95, avg = 0.0, 0.0, 0.0

        per_source_fps = {s_id: s.fps for s_id, s in self.sources.items()}
        total_fps = round(sum(per_source_fps.values()), 1)

        return {
            "latency": {
                "avg_ms": avg,
                "p50_ms": p50,
                "p95_ms": p95,
                "samples": len(lats),
            },
            "throughput": {
                "effective_total_fps": total_fps,
                "per_source_fps": per_source_fps,
            },
            "queue": {
                "pending_queue_depth": self._frame_queue.qsize(),
                "dropped_frames": self.total_dropped_frames,
            },
            "processed_totals": {
                "frames": self.total_processed,
                "unit_events": self.total_published_events,
            },
        }

    def get_latest_frame_jpeg(self, source_id: str) -> bytes:
        """Returns the latest annotated JPEG frame bytes or a styled placeholder."""
        state = self.sources.get(source_id)
        if state and state.latest_annotated_jpeg:
            return state.latest_annotated_jpeg
        return self._create_placeholder_frame(f"AWAITING STREAM: {source_id}")

    async def check_module3_status(self) -> Dict[str, Any]:
        """Queries Module 3 Domain Fusion health endpoint to verify event consumption."""
        now_t = time.time()
        if now_t - self._m3_last_check < 1.5 and self._m3_status != "UNKNOWN":
            return {
                "reachable": self._m3_reachable,
                "status": self._m3_status,
                "events_processed": self._m3_events_processed,
                "active_alerts_count": self._m3_active_alerts,
                "checked_at": self._m3_checked_at,
            }

        url = "http://module3:8003/health"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Module2-LiveConsumer"})
            with urllib.request.urlopen(req, timeout=0.8) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    details = data.get("details", {})
                    self._m3_reachable = True
                    self._m3_status = data.get("state", "HEALTHY")
                    self._m3_events_processed = int(details.get("events_processed", 0))
                    self._m3_active_alerts = int(details.get("active_alerts_count", 0))
                    self._m3_checked_at = data.get("checked_at", now_iso())
                    self._m3_last_check = now_t
        except Exception:
            self._m3_reachable = False
            self._m3_status = "OFFLINE"
            self._m3_last_check = now_t

        return {
            "reachable": self._m3_reachable,
            "status": self._m3_status,
            "events_processed": self._m3_events_processed,
            "active_alerts_count": self._m3_active_alerts,
            "checked_at": self._m3_checked_at,
        }

    async def get_pipeline_summary(self) -> Dict[str, Any]:
        """Provides a unified comprehensive C2 pipeline summary from Module 1 through Module 3."""
        m3_info = await self.check_module3_status()

        # Aggregate tracker metrics
        total_created = sum(s.tracker.tracks_created_total for s in self.sources.values())
        total_recovered = sum(s.tracker.tracks_recovered_total for s in self.sources.values())
        total_lost = sum(s.tracker.tracks_lost_total for s in self.sources.values())
        active_tracks_all = sum(len(s.active_tracks) for s in self.sources.values())

        # Latency statistics
        lats = list(self.global_latencies_ms)
        p50 = round(float(np.percentile(lats, 50)), 2) if lats else 0.0
        p95 = round(float(np.percentile(lats, 95)), 2) if lats else 0.0
        avg_lat = round(float(np.mean(lats)), 2) if lats else 0.0
        curr_lat = round(lats[-1], 2) if lats else 0.0

        # Moving FPS
        per_source_fps = {s_id: s.fps for s_id, s in self.sources.items()}
        effective_fps = round(sum(per_source_fps.values()), 1)

        total_dets = sum(s.total_detections for s in self.sources.values())
        avg_dets_per_frame = round(total_dets / max(1, self.total_processed), 2)

        # Unique tracks count from database
        try:
            db_stats = self.db.get_stats()
            unique_tracks_db = db_stats.get("total_tracks", 0)
        except Exception:
            unique_tracks_db = total_created

        # Stage statuses
        any_cam_active = any(s.get_status() == "connected_and_processing" for s in self.sources.values())
        m1_stage = "Active" if any_cam_active or self.total_received > 0 else "Idle"
        sf_stage = "Active" if self.total_received > 0 else "Idle"
        m2_stage = "Active" if self._is_running else "Error"
        yolo_stage = "Active" if self._is_running and self.total_processed > 0 else ("Idle" if self._is_running else "Error")
        bytetrack_stage = "Active" if self.sources else "Idle"
        ue_stage = "Active" if self.total_published_events > 0 else "Idle"
        nats_stage = "Active" if self.is_nats_connected else "Degraded"
        m3_stage = "Active" if m3_info.get("reachable") else "Degraded"

        authorized_frames = max(0, self.total_received - self.total_rejected_unauthorized - self.total_checksum_failures - self.total_duplicate_frames)

        sources_detail = {}
        for s_id in {"laptop-webcam-01", "phone-cam-01", "phone-cam-02"}.union(self.sources.keys()):
            s = self.sources.get(s_id)
            if s:
                sources_detail[s_id] = {
                    "source_id": s_id,
                    "status": s.get_status(),
                    "fps": s.fps,
                    "last_sequence": s.last_sequence,
                    "last_seen": s.last_seen,
                    "total_frames": s.total_frames_processed,
                    "total_detections": s.total_detections,
                    "active_tracks_count": len(s.active_tracks),
                    "avg_inference_ms": round(float(np.mean(s.latencies_ms)), 2) if s.latencies_ms else 0.0,
                    "tracks_created": s.tracker.tracks_created_total,
                    "tracks_recovered": s.tracker.tracks_recovered_total,
                    "tracks_lost": s.tracker.tracks_lost_total,
                }
            else:
                sources_detail[s_id] = {
                    "source_id": s_id,
                    "status": "no_frames_yet",
                    "fps": 0.0,
                    "last_sequence": 0,
                    "last_seen": None,
                    "total_frames": 0,
                    "total_detections": 0,
                    "active_tracks_count": 0,
                    "avg_inference_ms": 0.0,
                    "tracks_created": 0,
                    "tracks_recovered": 0,
                    "tracks_lost": 0,
                }

        return {
            "service_id": "module2-unit-ai",
            "uptime_seconds": round(time.time() - self.start_time, 1),
            "input": {
                "source": "Module 1",
                "total_frames_received": self.total_received,
                "total_frames_processed": self.total_processed,
                "authorized_frames": authorized_frames,
                "rejected_unauthorized": self.total_rejected_unauthorized,
                "checksum_failures": self.total_checksum_failures,
                "duplicate_frames": self.total_duplicate_frames,
                "out_of_order_frames": self.total_out_of_order_frames,
                "dropped_frames": self.total_dropped_frames,
                "pending_queue_depth": self._frame_queue.qsize(),
                "incoming_fps": effective_fps,
                "last_received_iso": self.last_received_iso,
                "connected_sources_count": sum(1 for s in self.sources.values() if s.get_status() == "connected_and_processing"),
                "total_known_sources": len(sources_detail),
                "sources": sources_detail,
            },
            "processing": {
                "yolo_status": yolo_stage,
                "bytetrack_status": bytetrack_stage,
                "model_name": "yolov8n.pt",
                "model_id": self.detector.model_id,
                "model_hash": self.detector.model_hash,
                "device": self.detector.device,
                "confidence_threshold": self.conf_threshold,
                "current_latency_ms": curr_lat,
                "avg_latency_ms": avg_lat,
                "p50_latency_ms": p50,
                "p95_latency_ms": p95,
                "processing_fps": effective_fps,
                "total_detections": total_dets,
                "avg_detections_per_frame": avg_dets_per_frame,
                "active_tracks_count": active_tracks_all,
                "unique_tracks_count": max(unique_tracks_db, total_created),
                "tracks_created_total": total_created,
                "tracks_recovered_total": total_recovered,
                "tracks_lost_total": total_lost,
            },
            "output": {
                "destination": "Module 3 (Domain Fusion)",
                "subject": "hev.v1.unit.event",
                "nats_url": self.nats_url,
                "nats_connected": self.is_nats_connected,
                "stream_name": self.stream_name,
                "total_unit_events_generated": self.total_published_events,
                "total_unit_events_published": self.total_published_events,
                "publish_failures": self.total_publish_failures,
                "publication_rate_eps": round(effective_fps * max(1.0, avg_dets_per_frame), 1) if effective_fps > 0 else 0.0,
                "last_published_iso": self.last_published_iso,
                "module3_consumption": {
                    "reachable": m3_info.get("reachable", False),
                    "service_state": m3_info.get("status", "UNKNOWN"),
                    "events_processed": m3_info.get("events_processed", 0),
                    "active_alerts_count": m3_info.get("active_alerts_count", 0),
                    "delivery_verified": m3_info.get("events_processed", 0) >= self.total_published_events and self.total_published_events > 0,
                    "checked_at": m3_info.get("checked_at"),
                },
                "has_latest_payload": self.latest_unit_event_payload is not None,
            },
            "flow_stages": [
                {"name": "Module 1", "role": "Acquisition", "status": m1_stage},
                {"name": "SourceFrame", "role": "NATS Ingest", "status": sf_stage},
                {"name": "Module 2", "role": "Unit AI Service", "status": m2_stage},
                {"name": "YOLOv8n", "role": "Object Detection", "status": yolo_stage},
                {"name": "ByteTrack", "role": "Multi-Object Tracking", "status": bytetrack_stage},
                {"name": "UnitEvent", "role": "Standard Output", "status": ue_stage},
                {"name": "NATS JetStream", "role": "Integration Bus", "status": nats_stage},
                {"name": "Module 3", "role": "Domain Fusion", "status": m3_stage},
            ]
        }

    def get_recent_detections(
        self,
        source_id: Optional[str] = None,
        class_name: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Returns buffered real-time detection records with optional filters."""
        results = []
        for det in self.recent_detections:
            if source_id and det.get("source_id") != source_id:
                continue
            if class_name and det.get("class_name") != class_name:
                continue
            results.append(det)
            if len(results) >= limit:
                break
        return results

    def get_latest_unit_event(self) -> Dict[str, Any]:
        """Returns the most recent outgoing UnitEvent payload and envelope."""
        return {
            "has_event": self.latest_unit_event_payload is not None,
            "subject": "hev.v1.unit.event",
            "published_at": self.last_published_iso,
            "envelope": self.latest_unit_event_envelope,
            "payload": self.latest_unit_event_payload,
        }

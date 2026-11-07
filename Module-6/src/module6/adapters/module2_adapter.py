"""Module 2 to Module 6 NATS Integration Adapter.

Provides a robust, non-invasive adapter that subscribes to Module 1's SourceFrame
messages over NATS JetStream, executes Module 2's real Unit AI pipeline
(YOLOv8n UnitDetector, IOUTracker, LocalRuleEngine), constructs frozen v1
CommonMessageEnvelopes wrapping UnitEvent payloads, validates them against
authoritative schemas, and publishes them back to NATS JetStream. Also provides
contract-compliant ServiceHealth reporting to Module 6's health aggregator.

Key Guarantees:
1. Real AI Execution: Executes Module 2's actual UnitDetector and IOUTracker.
   Never mocks, fabricates, or stubs AI inferences in production.
2. Non-invasive: Zero modifications to Module 1, Module 2, or frozen schemas.
3. At-least-once / Deduplicated: JetStream durable consumer with explicit manual
   acknowledgement. A bounded LRU event ID cache and persisted checkpoint prevent
   duplicate inference and publication on redeliveries.
4. Schema Strictness: Employs Module 6's authoritative validate_message engine
   before publication and upon reception.
5. Error Resilience: Security rejections, malformed messages, or missing frames
   are safely handled and recorded without crashing the service or entering
   infinite poison-pill retry loops.
6. Graceful Shutdown & Health: Periodic ServiceHealth reporting and clean
   drain/unsubscription on termination.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
import uuid

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import numpy as np
except ImportError:
    np = None

from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.health import HealthState, normalize_health_state
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType, get_topic, is_valid_subject
from module6.validator import validate_message

logger = logging.getLogger(__name__)


def _find_workspace_root() -> Path:
    """Locate the workspace root directory containing 'Module 2' and 'Module-6'."""
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and (Path(env_root) / "Module 2").exists():
        return Path(env_root)
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "Module 2").exists():
            return parent
    for candidate in [Path("E:/IBM project"), current.parents[3].parent / "IBM project"]:
        if candidate.exists() and (candidate / "Module 2").exists():
            return candidate
    return current.parents[3]


WORKSPACE_ROOT = _find_workspace_root()
DEFAULT_MODULE2_DIR = WORKSPACE_ROOT / "Module 2"
DEFAULT_MODULE1_DIR = WORKSPACE_ROOT / "Module 1"
DEFAULT_CHECKPOINT_PATH = (
    WORKSPACE_ROOT / "Module-6" / "data" / "checkpoints" / "module2_adapter_checkpoint.json"
)
DEFAULT_WEIGHTS_PATH = DEFAULT_MODULE2_DIR / "yolov8n.pt"


def _ensure_module2_in_syspath(module2_dir: Path) -> None:
    """Ensure Module 2 directory is on sys.path for importing detector, tracker, rules."""
    dir_str = str(module2_dir.resolve())
    if dir_str not in sys.path:
        sys.path.insert(0, dir_str)


# Ensure Module 2 is importable
_ensure_module2_in_syspath(DEFAULT_MODULE2_DIR)

from detector import Detection, UnitDetector
from rules import LocalRuleEngine, NormalizedRect, SourceRuleConfig
from tracker import IOUTracker


def sha256_of_file(path: Path) -> str:
    """Compute sha256 checksum of a file in standard 'sha256:<hex>' format."""
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return f"sha256:{h.hexdigest()}"


def now_iso() -> str:
    """Return UTC ISO 8601 string ending in Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass
class Module2AdapterConfig:
    """Runtime configuration for the Module 2 Integration Adapter."""

    nats_url: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE6_NATS_URL", os.environ.get("NATS_URL", DEFAULT_NATS_URL)
        )
    )
    stream_name: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE6_STREAM_NAME", DEFAULT_STREAM_NAME
        )
    )
    input_subject: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_INPUT_SUBJECT", "hev.v1.source.frame"
        )
    )
    output_subject: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_OUTPUT_SUBJECT", "hev.v1.unit.event"
        )
    )
    health_subject: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_HEALTH_SUBJECT", "hev.v1.service.health"
        )
    )
    consumer_name: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_CONSUMER_NAME", "module2_unit_ai_processor"
        )
    )
    service_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_SERVICE_ID", "module2-unit-ai"
        )
    )
    producer: str = "Module 2"
    run_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_RUN_ID", f"run-m2-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
    )
    weights_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE2_WEIGHTS_PATH", str(DEFAULT_WEIGHTS_PATH))
        )
    )
    conf_threshold: float = field(
        default_factory=lambda: float(os.environ.get("MODULE2_CONF_THRESHOLD", "0.35"))
    )
    device: str = field(
        default_factory=lambda: os.environ.get("MODULE2_DEVICE", "cpu")
    )
    checkpoint_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE2_CHECKPOINT_PATH", str(DEFAULT_CHECKPOINT_PATH))
        )
    )
    max_history_event_ids: int = 10000
    max_retries: int = 3
    verify_checksums: bool = field(
        default_factory=lambda: os.environ.get(
            "MODULE2_VERIFY_CHECKSUMS", "false"
        ).lower() in ("1", "true", "yes")
    )
    roi_zone: Optional[str] = field(
        default_factory=lambda: os.environ.get("MODULE2_ROI_ZONE", None)
    )
    health_interval: float = 10.0
    save_preview: bool = False
    log_level: str = field(
        default_factory=lambda: os.environ.get("MODULE2_LOG_LEVEL", "INFO")
    )
    module2_dir: Path = field(default_factory=lambda: DEFAULT_MODULE2_DIR)
    workspace_root: Path = field(default_factory=lambda: WORKSPACE_ROOT)


@dataclass
class AdapterTelemetry:
    """Execution telemetry for Module 2 Adapter."""

    processed_frames: int = 0
    published_unit_events: int = 0
    rejected_unauthorized: int = 0
    checksum_failures: int = 0
    missing_frame_files: int = 0
    duplicate_frames_skipped: int = 0
    malformed_messages: int = 0
    publish_errors: int = 0
    processing_errors: int = 0
    latencies: list[float] = field(default_factory=list)
    start_time: float = field(default_factory=time.time)

    @property
    def uptime_seconds(self) -> float:
        return round(time.time() - self.start_time, 1)

    @property
    def latency_p50_ms(self) -> float:
        if not self.latencies:
            return 0.0
        return round(float(np.percentile(self.latencies, 50)), 2)

    @property
    def latency_p95_ms(self) -> float:
        if not self.latencies:
            return 0.0
        return round(float(np.percentile(self.latencies, 95)), 2)

    @property
    def throughput_fps(self) -> float:
        up = self.uptime_seconds
        if up <= 0.0:
            return 0.0
        return round(self.processed_frames / up, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "processed_frames": self.processed_frames,
            "published_unit_events": self.published_unit_events,
            "rejected_unauthorized_frames": self.rejected_unauthorized,
            "checksum_failures": self.checksum_failures,
            "missing_frame_files": self.missing_frame_files,
            "duplicate_frames_skipped": self.duplicate_frames_skipped,
            "malformed_messages": self.malformed_messages,
            "publish_errors": self.publish_errors,
            "processing_errors": self.processing_errors,
            "latency_p50_ms": self.latency_p50_ms,
            "latency_p95_ms": self.latency_p95_ms,
            "throughput_fps": self.throughput_fps,
            "uptime_seconds": self.uptime_seconds,
        }


class Module2Adapter:
    """Non-invasive adapter integrating Module 2 AI processing with Module 6 NATS JetStream."""

    def __init__(
        self,
        config: Optional[Module2AdapterConfig] = None,
        bus: Optional[NatsBus] = None,
        detector: Optional[UnitDetector] = None,
    ):
        self.config = config or Module2AdapterConfig()
        _ensure_module2_in_syspath(self.config.module2_dir)

        self.bus = bus or NatsBus(servers=self.config.nats_url, name="module2-adapter")
        self._owns_bus = bus is None

        # Resolve weights path
        weights = Path(self.config.weights_path)
        if not weights.exists():
            cand = self.config.module2_dir / weights
            if cand.exists():
                weights = cand
        self._resolved_weights_path = weights

        # Initialize detector: allows dependency injection for tests
        if detector is not None:
            self.detector = detector
        else:
            self.detector = UnitDetector(
                weights_path=str(self._resolved_weights_path),
                conf_threshold=self.config.conf_threshold,
                device=self.config.device,
            )

        # Trackers and Rule Engines keyed by camera source_id
        self._trackers: dict[str, IOUTracker] = {}
        self._rule_engines: dict[str, LocalRuleEngine] = {}

        # Deduplication cache (LRU set and deque)
        self._processed_event_ids: Set[str] = set()
        self._event_id_queue: deque[str] = deque()

        # Telemetry
        self.telemetry = AdapterTelemetry()

        # State and lifecycle
        self._subscription = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._is_running = False
        self._current_state = HealthState.HEALTHY.value

        # Restore from checkpoint if available
        self._load_checkpoint()

    # -------------------------------------------------------------------------
    # Checkpointing and Deduplication
    # -------------------------------------------------------------------------

    def _load_checkpoint(self) -> None:
        """Load known processed event IDs and state from persistent checkpoint."""
        ckpt_path = self.config.checkpoint_path
        if not ckpt_path.exists():
            return
        try:
            data = json.loads(ckpt_path.read_text(encoding="utf-8"))
            known_ids = data.get("processed_event_ids", [])
            for eid in known_ids:
                if eid not in self._processed_event_ids:
                    self._processed_event_ids.add(eid)
                    self._event_id_queue.append(eid)
            # Enforce max history
            while len(self._event_id_queue) > self.config.max_history_event_ids:
                oldest = self._event_id_queue.popleft()
                self._processed_event_ids.discard(oldest)
            logger.info("Restored %d event IDs from checkpoint %s", len(self._processed_event_ids), ckpt_path)
        except Exception as exc:
            logger.warning("Failed to load checkpoint from %s: %s", ckpt_path, exc)

    def _save_checkpoint(self) -> None:
        """Atomically persist processed event IDs and telemetry to disk."""
        ckpt_path = self.config.checkpoint_path
        try:
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            temp_path = ckpt_path.with_suffix(".tmp")
            data = {
                "last_updated": datetime.now(timezone.utc).isoformat(),
                "run_id": self.config.run_id,
                "processed_event_ids": list(self._processed_event_ids)[-self.config.max_history_event_ids:],
                "telemetry": self.telemetry.to_dict(),
            }
            temp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temp_path.replace(ckpt_path)
        except Exception as exc:
            logger.error("Failed to save checkpoint to %s: %s", ckpt_path, exc)

    def _record_processed_event(self, event_id: str) -> None:
        """Record an event_id as processed in the deduplication cache."""
        if event_id not in self._processed_event_ids:
            self._processed_event_ids.add(event_id)
            self._event_id_queue.append(event_id)
            if len(self._event_id_queue) > self.config.max_history_event_ids:
                oldest = self._event_id_queue.popleft()
                self._processed_event_ids.discard(oldest)

    # -------------------------------------------------------------------------
    # Pipeline Component Accessors
    # -------------------------------------------------------------------------

    def get_tracker(self, source_id: str) -> IOUTracker:
        """Obtain or instantiate an IOUTracker instance dedicated to a camera source."""
        if source_id not in self._trackers:
            tracker_state_dir = self.config.module2_dir / "data" / "tracker_state"
            self._trackers[source_id] = IOUTracker(
                source_id=source_id,
                state_dir=tracker_state_dir,
            )
        return self._trackers[source_id]

    def get_rule_engine(self, source_id: str) -> LocalRuleEngine:
        """Obtain or instantiate a LocalRuleEngine instance for a camera source."""
        if source_id not in self._rule_engines:
            rule_config = SourceRuleConfig(source_id=source_id)
            if self.config.roi_zone:
                try:
                    parts = [float(p.strip()) for p in self.config.roi_zone.split(",")]
                    rule_config.restricted_zones["restricted_area"] = NormalizedRect(*parts)
                except Exception as e:
                    logger.warning("Invalid ROI zone specification '%s': %s", self.config.roi_zone, e)
            self._rule_engines[source_id] = LocalRuleEngine(rule_config)
        return self._rule_engines[source_id]

    def resolve_frame_path(self, frame_ref: str) -> Optional[Path]:
        """Resolve a frame_ref path to an existing local file across possible root directories."""
        if not frame_ref:
            return None

        ref_path = Path(frame_ref)
        if ref_path.is_absolute() and ref_path.exists():
            return ref_path

        # Candidate base directories
        candidates = [
            self.config.module2_dir / frame_ref,
            self.config.workspace_root / frame_ref,
            self.config.workspace_root / "Module 1" / frame_ref,
            self.config.workspace_root / "Module 2" / frame_ref,
        ]

        # Normalized separator variants
        norm_ref = frame_ref.replace("\\", "/").lstrip("/")
        candidates.extend([
            self.config.module2_dir / norm_ref,
            self.config.workspace_root / norm_ref,
            self.config.workspace_root / "Module 1" / norm_ref,
            self.config.workspace_root / "Module 2" / norm_ref,
        ])

        for cand in candidates:
            if cand.exists():
                return cand.resolve()

        return None

    # -------------------------------------------------------------------------
    # Core AI Processing Pipeline
    # -------------------------------------------------------------------------

    async def process_source_frame(
        self,
        message: dict[str, Any],
        publish: bool = True,
    ) -> list[dict[str, Any]]:
        """Process a SourceFrame message through Module 2's AI pipeline and publish UnitEvents.

        Args:
            message: Complete message envelope or payload dictionary.
            publish: Whether to publish validated UnitEvents to NATS JetStream.

        Returns:
            List of generated and validated UnitEvent envelopes.

        Raises:
            Exception: If unhandled errors occur during processing or publishing.
        """
        # 1. Unpack Envelope vs Payload
        if "payload" in message and isinstance(message["payload"], dict):
            envelope = message
            payload = message["payload"]
            correlation_id = envelope.get("correlation_id") or payload.get("event_id")
        else:
            envelope = {}
            payload = message
            correlation_id = payload.get("event_id")

        event_id = str(payload.get("event_id", ""))
        source_id = str(payload.get("source_id", "default-source"))
        sequence = int(payload.get("sequence", 0))
        frame_ref = str(payload.get("frame_ref", ""))
        auth_status = str(payload.get("authorization_status", "authorized"))
        checksum = str(payload.get("checksum", ""))

        if not event_id:
            logger.warning("Received SourceFrame missing event_id: %s", payload)
            self.telemetry.malformed_messages += 1
            return []

        # 2. Deduplication Gate
        if event_id in self._processed_event_ids:
            logger.debug("Duplicate SourceFrame event_id '%s' skipped.", event_id)
            self.telemetry.duplicate_frames_skipped += 1
            return []

        # 3. Security Check: Authorization
        if auth_status != "authorized":
            logger.info("Security boundary: Rejected non-authorized frame '%s' (status: %s)", event_id, auth_status)
            self.telemetry.rejected_unauthorized += 1
            self._record_processed_event(event_id)
            self._save_checkpoint()
            return []

        # 4. Resolve Frame File
        frame_path = self.resolve_frame_path(frame_ref)
        if frame_path is None or not frame_path.exists():
            logger.warning("Frame reference '%s' could not be resolved on disk for event '%s'.", frame_ref, event_id)
            self.telemetry.missing_frame_files += 1
            # Mark processed to avoid infinite loop on unresolvable path
            self._record_processed_event(event_id)
            self._save_checkpoint()
            return []

        # 5. Security Check: Checksum Integrity
        if self.config.verify_checksums:
            computed_checksum = sha256_of_file(frame_path)
            if computed_checksum != checksum:
                logger.error(
                    "Checksum mismatch on frame '%s': expected %s, got %s",
                    frame_path, checksum, computed_checksum
                )
                self.telemetry.checksum_failures += 1
                self._record_processed_event(event_id)
                self._save_checkpoint()
                return []

        # 6. Load Image
        frame = cv2.imread(str(frame_path))
        if frame is None:
            logger.error("Failed to decode image at '%s' with OpenCV.", frame_path)
            self.telemetry.missing_frame_files += 1
            self._record_processed_event(event_id)
            self._save_checkpoint()
            return []

        # 7. Detection & Latency Measurement
        detections, lat_ms = self.detector.detect_with_timing(frame)
        self.telemetry.latencies.append(lat_ms)
        if len(self.telemetry.latencies) > 1000:
            self.telemetry.latencies.pop(0)

        # 8. Tracking
        tracker = self.get_tracker(source_id)
        assigned = tracker.update(detections)
        self.telemetry.processed_frames += 1

        # 9. Rule Evaluation & UnitEvent Construction
        rule_engine = self.get_rule_engine(source_id)
        produced_envelopes: list[dict[str, Any]] = []

        for det, track_id in assigned:
            condition = rule_engine.evaluate(det, track_id, sequence)

            unit_event_payload = {
                "event_id": str(uuid.uuid4()),
                "parent_frame_id": event_id,
                "model_id": self.detector.model_id,
                "model_hash": self.detector.model_hash,
                "class": det.class_name,
                "track_id": track_id,
                "source_id": source_id,
                "confidence": round(float(det.confidence), 4),
                "region": {
                    "x": round(float(det.x), 4),
                    "y": round(float(det.y), 4),
                    "width": round(float(det.width), 4),
                    "height": round(float(det.height), 4),
                },
                "observed_at": now_iso(),
            }
            if condition:
                unit_event_payload["local_condition"] = condition

            unit_envelope = build_envelope(
                message_type=MessageType.UNIT_EVENT,
                payload=unit_event_payload,
                producer=self.config.producer,
                run_id=self.config.run_id,
                correlation_id=correlation_id,
                causation_id=event_id,
                validate=True,
            )
            produced_envelopes.append(unit_envelope)

        # 10. Publish to NATS JetStream (if requested and connected)
        if publish:
            for env in produced_envelopes:
                try:
                    await self.bus.publish(
                        message=env,
                        validate=True,
                        subject=self.config.output_subject,
                    )
                    self.telemetry.published_unit_events += 1
                except Exception as pub_err:
                    self.telemetry.publish_errors += 1
                    logger.error("Failed to publish UnitEvent %s to %s: %s", env.get("message_id"), self.config.output_subject, pub_err)
                    raise

        # 11. Mark Completed & Checkpoint
        self._record_processed_event(event_id)
        self._save_checkpoint()

        logger.debug(
            "Processed frame %s (%s seq %d): %d detections, %d UnitEvents published (%.1fms)",
            event_id, source_id, sequence, len(detections), len(produced_envelopes), lat_ms
        )
        return produced_envelopes

    # -------------------------------------------------------------------------
    # NATS JetStream Consumer and Subscription
    # -------------------------------------------------------------------------

    async def connect_and_prepare(self) -> None:
        """Connect to NATS and ensure the stream exists."""
        if not self.bus.is_connected:
            await self.bus.connect()
        try:
            await self.bus.js.stream_info(self.config.stream_name)
        except Exception:
            await self.bus.ensure_stream(stream_name=self.config.stream_name)

    async def _message_handler(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Handle incoming NATS JetStream messages with reliable manual acknowledgement."""
        event_id = decoded.get("payload", {}).get("event_id") if isinstance(decoded.get("payload"), dict) else decoded.get("event_id")

        try:
            # Process frame and publish UnitEvents
            await self.process_source_frame(decoded, publish=True)
            # Acknowledge ONLY after all UnitEvents are safely published to NATS
            await raw_msg.ack()
        except ContractValidationError as cve:
            logger.warning("Contract validation error on SourceFrame (%s): %s", event_id, cve)
            self.telemetry.malformed_messages += 1
            # Contract invalid messages cannot be repaired by retrying; acknowledge to avoid stream blockage
            await raw_msg.ack()
        except Exception as exc:
            logger.error("Error processing SourceFrame (%s): %s", event_id, exc)
            self.telemetry.processing_errors += 1
            # Do NOT acknowledge; JetStream redelivers or NAK with brief delay
            try:
                await raw_msg.nak()
            except Exception:
                pass

    async def start_consumer(self) -> Any:
        """Start push consumer subscription on the SourceFrame subject."""
        await self.connect_and_prepare()

        logger.info(
            "Subscribing to '%s' with durable consumer '%s'...",
            self.config.input_subject, self.config.consumer_name
        )

        sub = await self.bus.subscribe(
            subject=self.config.input_subject,
            callback=self._message_handler,
            durable=self.config.consumer_name,
            validate_received=True,
            manual_ack=True,
        )
        self._subscription = sub
        self._is_running = True
        return sub

    async def process_batch(self, batch_size: int = 10, timeout: float = 2.0) -> list[dict[str, Any]]:
        """Fetch and process a discrete batch of SourceFrame messages (pull mode)."""
        await self.connect_and_prepare()

        raw_messages = await self.bus.fetch_messages(
            subject=self.config.input_subject,
            durable=self.config.consumer_name,
            stream_name=self.config.stream_name,
            batch=batch_size,
            timeout=timeout,
            validate_received=True,
            ack=False,
        )

        all_published = []
        for msg in raw_messages:
            events = await self.process_source_frame(msg, publish=True)
            all_published.extend(events)

        return all_published

    # -------------------------------------------------------------------------
    # Health Reporting & Lifecycle
    # -------------------------------------------------------------------------

    def get_health_details(self) -> dict[str, Any]:
        """Produce structured telemetry dictionary matching ServiceHealth details schema."""
        return {
            "model_id": self.detector.model_id,
            "model_hash": self.detector.model_hash,
            "device": self.config.device,
            "conf_threshold": self.config.conf_threshold,
            "weights_path": str(self._resolved_weights_path.name),
            "active_sources": list(self._trackers.keys()),
            "telemetry": self.telemetry.to_dict(),
        }

    async def publish_health(
        self,
        state: Union[str, HealthState] = HealthState.HEALTHY,
        details: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Publish a contract-compliant ServiceHealth message to NATS JetStream."""
        normalized_state = normalize_health_state(state)
        self._current_state = normalized_state

        health_details = details if details is not None else self.get_health_details()

        payload = {
            "event_id": str(uuid.uuid4()),
            "service_id": self.config.service_id,
            "state": normalized_state,
            "version": "1.0.0",
            "checked_at": now_iso(),
            "details": health_details,
        }

        envelope = build_envelope(
            message_type=MessageType.SERVICE_HEALTH,
            payload=payload,
            producer=self.config.producer,
            run_id=self.config.run_id,
            validate=True,
        )

        if self.bus.is_connected:
            await self.bus.publish(
                message=envelope,
                validate=True,
                subject=self.config.health_subject,
            )
            logger.debug("Published ServiceHealth (%s) for %s", normalized_state, self.config.service_id)

        return envelope

    async def _heartbeat_loop(self) -> None:
        """Background loop emitting periodic ServiceHealth heartbeats."""
        logger.info("Started periodic ServiceHealth heartbeat loop (interval: %.1fs)", self.config.health_interval)
        while not self._stop_event.is_set():
            try:
                await self.publish_health(state=self._current_state)
            except Exception as exc:
                logger.warning("Heartbeat publication failed: %s", exc)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.config.health_interval)
            except asyncio.TimeoutError:
                pass

    def start_heartbeat(self) -> None:
        """Start the background heartbeat task if not already running."""
        if self._heartbeat_task is None or self._heartbeat_task.done():
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    async def run_continuous(self) -> None:
        """Run continuous event-driven processing loop until stopped."""
        await self.start_consumer()
        self.start_heartbeat()
        logger.info("Module 2 Adapter running in continuous mode. Waiting for frames...")
        await self._stop_event.wait()

    def stop(self) -> None:
        """Signal adapter shutdown."""
        logger.info("Module 2 Adapter stop signaled.")
        self._stop_event.set()
        self._is_running = False

    async def close(self) -> None:
        """Gracefully drain subscriptions, stop background tasks, and close NATS connection."""
        self.stop()
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

        # Publish final stopped health status
        try:
            if self.bus.is_connected:
                await self.publish_health(state="stopped")
        except Exception:
            pass

        self._save_checkpoint()

        if self._owns_bus and self.bus.is_connected:
            await self.bus.close()
        logger.info("Module 2 Adapter closed cleanly.")

    async def __aenter__(self) -> "Module2Adapter":
        await self.connect_and_prepare()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

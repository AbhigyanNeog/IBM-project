"""Module 5 to Module 6 NATS Integration Adapter.

Provides a robust, non-invasive adapter that connects Module 5 (Shared Operational
Picture / Tactical Projection & Decision Support) to Module 6's NATS JetStream
integration bus.

Consumes:
- Module 2 UnitEvents ('hev.v1.unit.event')
- Module 3 DomainAlerts ('hev.v1.domain.alert')
- Module 1 SourceHealth ('hev.v1.source.health')
- (Pending Module 4: Recommendations and DecisionStatus are marked UNAVAILABLE)

Produces:
- Module 5 Projector StateUpdates ('hev.v1.state.update') for God's Eye View clients
- Module 5 Operator ApprovalDecisions ('hev.v1.approval.decision') on explicit operator action
- Module 5 ServiceHealth ('hev.v1.service.health') for Module 6 health aggregator

Key Guarantees:
1. Real Shared Operational Picture (SOP): Maintains actual state stores for tracks,
   alerts, and sensors; generates monotonically sequenced, hash-verified StateUpdates.
2. Non-invasive: Zero modifications to Modules 1, 2, or 3, and keeps Module 5 pristine.
3. Strict Schema Conformance: All produced envelopes validate against frozen Draft 2020-12
   schemas (state_update.json, approval_decision.json, service_health.json, envelope.json).
4. Missing Module 4 Isolation: Does NOT invent, fabricate, or fake Recommendation or
   DecisionStatus messages. Keeps unavailable inputs clearly marked as pending.
5. At-least-once / Deduplicated: JetStream durable consumers with manual ACK. Bounded LRU
   cache and persistent JSON checkpoint prevent duplicate processing on redeliveries.
6. Error Resilience: Contract violations are safely ACKed as poison pills to avoid stream
   deadlocks, while transient network errors are rejected with NAK for retry.
7. ServiceHealth Telemetry: Reports continuous operational health to Module 6 aggregator.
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

from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.health import HealthState, normalize_health_state
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType, get_topic, is_valid_subject
from module6.validator import validate_message

logger = logging.getLogger(__name__)


def _find_workspace_root() -> Path:
    """Locate the workspace root directory containing 'Module 5' and 'Module-6'."""
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and (Path(env_root) / "Module 5").exists():
        return Path(env_root)
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "Module 5").exists():
            return parent
    for candidate in [Path("E:/IBM project"), current.parents[3].parent / "IBM project"]:
        if candidate.exists() and (candidate / "Module 5").exists():
            return candidate
    return current.parents[3]


WORKSPACE_ROOT = _find_workspace_root()
DEFAULT_MODULE5_DIR = WORKSPACE_ROOT / "Module 5"
DEFAULT_CHECKPOINT_PATH = (
    WORKSPACE_ROOT / "Module-6" / "data" / "checkpoints" / "module5_adapter_checkpoint.json"
)


def now_iso() -> str:
    """Return UTC ISO 8601 string ending in Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def compute_sha256_digest(data: Any) -> str:
    """Compute standard 'sha256:<hex>' digest over canonically sorted JSON representation."""
    if isinstance(data, (dict, list)):
        serialized = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    elif isinstance(data, bytes):
        serialized = data
    else:
        serialized = str(data).encode("utf-8")
    return f"sha256:{hashlib.sha256(serialized).hexdigest()}"


# -----------------------------------------------------------------------------
# Shared Operational Picture (SOP) Real State Entities
# -----------------------------------------------------------------------------

@dataclass
class SOPTrackEntity:
    """Track entity state in the Shared Operational Picture."""
    track_id: str
    class_name: str
    confidence: float
    source_id: str
    region: dict[str, Any]
    first_seen: str
    last_seen: str
    observation_count: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "class": self.class_name,
            "confidence": round(self.confidence, 4),
            "source_id": self.source_id,
            "region": self.region,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "observation_count": self.observation_count,
        }


@dataclass
class SOPAlertEntity:
    """Alert entity state in the Shared Operational Picture."""
    alert_id: str
    primary_class: str
    zone: str
    risk_level: str
    risk_score: float
    confidence: float
    supporting_event_ids: list[str]
    participating_sources: list[str]
    spatial_estimate: dict[str, Any]
    explanation: str
    valid_until: str
    status: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "primary_class": self.primary_class,
            "zone": self.zone,
            "risk_level": self.risk_level,
            "risk_score": round(self.risk_score, 4),
            "confidence": round(self.confidence, 4),
            "supporting_event_ids": self.supporting_event_ids,
            "participating_sources": self.participating_sources,
            "spatial_estimate": self.spatial_estimate,
            "explanation": self.explanation,
            "valid_until": self.valid_until,
            "status": self.status,
            "updated_at": self.updated_at,
        }


@dataclass
class SOPSensorEntity:
    """Sensor availability entity state in the Shared Operational Picture."""
    source_id: str
    state: str
    last_seen: str
    frame_rate: float
    drop_count: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "state": self.state,
            "last_seen": self.last_seen,
            "frame_rate": round(self.frame_rate, 2),
            "drop_count": self.drop_count,
            "reason": self.reason,
        }


class SharedOperationalPicture:
    """Real In-Memory Shared Operational Picture (SOP) Projector for Module 5."""

    def __init__(self, initial_stream_version: int = 0):
        self.stream_version: int = initial_stream_version
        self.tracks: dict[str, SOPTrackEntity] = {}
        self.alerts: dict[str, SOPAlertEntity] = {}
        self.sensors: dict[str, SOPSensorEntity] = {}
        self.decisions: dict[str, dict[str, Any]] = {}
        self.module4_status: str = "PENDING_MODULE_4_UNAVAILABLE"

    def record_track(self, payload: dict[str, Any]) -> Tuple[dict[str, Any], str]:
        """Record or update an entity track from a UnitEvent.

        Returns:
            Tuple of (StateUpdate payload dictionary, operation string).
        """
        self.stream_version += 1
        track_id = str(payload.get("track_id", ""))
        class_name = str(payload.get("class", "unknown"))
        confidence = float(payload.get("confidence", 0.0))
        source_id = str(payload.get("source_id", "default-source"))
        region = payload.get("region", {})
        if not isinstance(region, dict):
            region = {"raw": region}
        observed_at = str(payload.get("observed_at", now_iso()))

        is_new = track_id not in self.tracks
        if is_new:
            entity = SOPTrackEntity(
                track_id=track_id,
                class_name=class_name,
                confidence=confidence,
                source_id=source_id,
                region=region,
                first_seen=observed_at,
                last_seen=observed_at,
                observation_count=1,
            )
            self.tracks[track_id] = entity
            operation = "UPSERT"
        else:
            entity = self.tracks[track_id]
            entity.last_seen = observed_at
            entity.confidence = confidence
            entity.region = region
            entity.observation_count += 1
            operation = "UPSERT"

        payload_dict = entity.to_dict()
        digest = compute_sha256_digest(payload_dict)

        state_update_payload = {
            "stream_version": self.stream_version,
            "entity_type": "Track",
            "entity_id": track_id,
            "operation": operation,
            "changed_at": now_iso(),
            "payload_hash": digest,
            "payload": payload_dict,
        }
        return state_update_payload, operation

    def record_alert(self, payload: dict[str, Any]) -> Tuple[dict[str, Any], str]:
        """Record or update a domain risk alert from a DomainAlert.

        Returns:
            Tuple of (StateUpdate payload dictionary, operation string).
        """
        self.stream_version += 1
        alert_id = str(payload.get("alert_id", ""))
        primary_class = str(payload.get("primary_class", "unknown"))
        zone = str(payload.get("zone", "ZONE_DEFAULT"))
        risk_level = str(payload.get("risk_level", "LOW"))
        risk_score = float(payload.get("risk_score", 0.0))
        confidence = float(payload.get("confidence", 0.0))
        supporting_event_ids = list(payload.get("supporting_event_ids", []))
        participating_sources = list(payload.get("participating_sources", []))
        spatial_estimate = payload.get("spatial_estimate", {})
        if not isinstance(spatial_estimate, dict):
            spatial_estimate = {"raw": spatial_estimate}
        explanation = str(payload.get("explanation", ""))
        valid_until = str(payload.get("valid_until", now_iso()))
        status = str(payload.get("status", "ACTIVE"))
        now_ts = now_iso()

        operation = "DELETE" if status.upper() == "EXPIRED" else "UPSERT"

        entity = SOPAlertEntity(
            alert_id=alert_id,
            primary_class=primary_class,
            zone=zone,
            risk_level=risk_level,
            risk_score=risk_score,
            confidence=confidence,
            supporting_event_ids=supporting_event_ids,
            participating_sources=participating_sources,
            spatial_estimate=spatial_estimate,
            explanation=explanation,
            valid_until=valid_until,
            status=status,
            updated_at=now_ts,
        )
        self.alerts[alert_id] = entity

        payload_dict = entity.to_dict()
        digest = compute_sha256_digest(payload_dict)

        state_update_payload = {
            "stream_version": self.stream_version,
            "entity_type": "Alert",
            "entity_id": alert_id,
            "operation": operation,
            "changed_at": now_ts,
            "payload_hash": digest,
            "payload": payload_dict,
        }
        return state_update_payload, operation

    def record_sensor(self, payload: dict[str, Any]) -> Tuple[dict[str, Any], str]:
        """Record or update a sensor telemetry status from SourceHealth.

        Returns:
            Tuple of (StateUpdate payload dictionary, operation string).
        """
        self.stream_version += 1
        source_id = str(payload.get("source_id", "default-source"))
        state = str(payload.get("state", "HEALTHY"))
        last_seen = str(payload.get("last_seen", now_iso()))
        frame_rate = float(payload.get("frame_rate", 0.0))
        drop_count = int(payload.get("drop_count", 0))
        reason = str(payload.get("reason", "Normal operation"))

        entity = SOPSensorEntity(
            source_id=source_id,
            state=state,
            last_seen=last_seen,
            frame_rate=frame_rate,
            drop_count=drop_count,
            reason=reason,
        )
        self.sensors[source_id] = entity
        operation = "UPSERT"

        payload_dict = entity.to_dict()
        digest = compute_sha256_digest(payload_dict)

        state_update_payload = {
            "stream_version": self.stream_version,
            "entity_type": "Sensor",
            "entity_id": source_id,
            "operation": operation,
            "changed_at": now_iso(),
            "payload_hash": digest,
            "payload": payload_dict,
        }
        return state_update_payload, operation

    def record_decision(self, payload: dict[str, Any]) -> Tuple[dict[str, Any], str]:
        """Record an explicit human operator approval decision."""
        self.stream_version += 1
        decision_id = str(payload.get("decision_id", ""))
        self.decisions[decision_id] = dict(payload)
        operation = "UPSERT"

        digest = compute_sha256_digest(payload)
        state_update_payload = {
            "stream_version": self.stream_version,
            "entity_type": "Decision",
            "entity_id": decision_id,
            "operation": operation,
            "changed_at": now_iso(),
            "payload_hash": digest,
            "payload": payload,
        }
        return state_update_payload, operation

    def get_snapshot(self) -> dict[str, Any]:
        """Generate a complete global snapshot of the Shared Operational Picture."""
        return {
            "stream_version": self.stream_version,
            "generated_at": now_iso(),
            "tracks": {k: v.to_dict() for k, v in self.tracks.items()},
            "alerts": {k: v.to_dict() for k, v in self.alerts.items()},
            "sensors": {k: v.to_dict() for k, v in self.sensors.items()},
            "decisions": dict(self.decisions),
            "module4_integration": self.module4_status,
        }


# -----------------------------------------------------------------------------
# Adapter Configuration and Telemetry
# -----------------------------------------------------------------------------

@dataclass
class Module5AdapterConfig:
    """Runtime configuration for the Module 5 Integration Adapter."""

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
    input_subject_unit_event: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_INPUT_UNIT_EVENT_SUBJECT", "hev.v1.unit.event"
        )
    )
    input_subject_domain_alert: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_INPUT_DOMAIN_ALERT_SUBJECT", "hev.v1.domain.alert"
        )
    )
    input_subject_source_health: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_INPUT_SOURCE_HEALTH_SUBJECT", "hev.v1.source.health"
        )
    )
    # Pending Module 4 subjects
    input_subject_recommendation: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_INPUT_RECOMMENDATION_SUBJECT", "hev.v1.recommendation"
        )
    )
    input_subject_decision_status: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_INPUT_DECISION_STATUS_SUBJECT", "hev.v1.decision.status"
        )
    )
    output_subject_state_update: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_OUTPUT_STATE_UPDATE_SUBJECT", "hev.v1.state.update"
        )
    )
    output_subject_approval_decision: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_OUTPUT_APPROVAL_DECISION_SUBJECT", "hev.v1.approval.decision"
        )
    )
    health_subject: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_HEALTH_SUBJECT", "hev.v1.service.health"
        )
    )
    consumer_name_ue: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_CONSUMER_NAME_UE", "module5_sop_processor_ue"
        )
    )
    consumer_name_da: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_CONSUMER_NAME_DA", "module5_sop_processor_da"
        )
    )
    consumer_name_sh: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_CONSUMER_NAME_SH", "module5_sop_processor_sh"
        )
    )
    consumer_name_unit_event: Optional[str] = None
    consumer_name_domain_alert: Optional[str] = None
    consumer_name_source_health: Optional[str] = None
    service_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_SERVICE_ID", "services/shared-operational-picture"
        )
    )
    producer_projector: str = "Module 5 projector"
    producer_decision: str = "Module 5"
    producer_health: str = "Module 5"
    run_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE5_RUN_ID", f"run-m5-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
    )
    checkpoint_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE5_CHECKPOINT_PATH", str(DEFAULT_CHECKPOINT_PATH))
        )
    )
    max_history_event_ids: int = 10000
    health_interval: float = 10.0
    enable_module4_standby: bool = False
    log_level: str = field(
        default_factory=lambda: os.environ.get("MODULE5_LOG_LEVEL", "INFO")
    )
    module5_dir: Path = field(default_factory=lambda: DEFAULT_MODULE5_DIR)
    workspace_root: Path = field(default_factory=lambda: WORKSPACE_ROOT)

    def __post_init__(self) -> None:
        if self.consumer_name_unit_event is not None:
            self.consumer_name_ue = self.consumer_name_unit_event
        if self.consumer_name_domain_alert is not None:
            self.consumer_name_da = self.consumer_name_domain_alert
        if self.consumer_name_source_health is not None:
            self.consumer_name_sh = self.consumer_name_source_health



@dataclass
class Module5Telemetry:
    """Execution telemetry for Module 5 Adapter."""

    processed_unit_events: int = 0
    processed_domain_alerts: int = 0
    processed_source_health: int = 0
    published_state_updates: int = 0
    published_approval_decisions: int = 0
    duplicate_events_skipped: int = 0
    malformed_messages: int = 0
    publish_errors: int = 0
    processing_errors: int = 0
    module4_pending_notices: int = 0
    latencies: list[float] = field(default_factory=list)
    start_time: float = field(default_factory=time.time)

    @property
    def uptime_seconds(self) -> float:
        return round(time.time() - self.start_time, 1)

    @property
    def latency_p50_ms(self) -> float:
        if not self.latencies:
            return 0.0
        import numpy as np
        return round(float(np.percentile(self.latencies, 50)), 2)

    @property
    def latency_p95_ms(self) -> float:
        if not self.latencies:
            return 0.0
        import numpy as np
        return round(float(np.percentile(self.latencies, 95)), 2)

    @property
    def throughput_eps(self) -> float:
        up = self.uptime_seconds
        if up <= 0.0:
            return 0.0
        total = (
            self.processed_unit_events
            + self.processed_domain_alerts
            + self.processed_source_health
        )
        return round(total / up, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "processed_unit_events": self.processed_unit_events,
            "processed_domain_alerts": self.processed_domain_alerts,
            "processed_source_health": self.processed_source_health,
            "published_state_updates": self.published_state_updates,
            "published_approval_decisions": self.published_approval_decisions,
            "duplicate_events_skipped": self.duplicate_events_skipped,
            "malformed_messages": self.malformed_messages,
            "publish_errors": self.publish_errors,
            "processing_errors": self.processing_errors,
            "module4_pending_notices": self.module4_pending_notices,
            "latency_p50_ms": self.latency_p50_ms,
            "latency_p95_ms": self.latency_p95_ms,
            "throughput_eps": self.throughput_eps,
            "uptime_seconds": self.uptime_seconds,
        }


# -----------------------------------------------------------------------------
# Module 5 Integration Adapter
# -----------------------------------------------------------------------------

class Module5Adapter:
    """Non-invasive adapter integrating Module 5 Shared Operational Picture with NATS JetStream."""

    def __init__(
        self,
        config: Optional[Module5AdapterConfig] = None,
        bus: Optional[NatsBus] = None,
        sop: Optional[SharedOperationalPicture] = None,
    ):
        self.config = config or Module5AdapterConfig()
        self.bus = bus or NatsBus(servers=self.config.nats_url, name="module5-adapter")
        self._owns_bus = bus is None

        # Telemetry and state tracking
        self.telemetry = Module5Telemetry()
        self._current_state = HealthState.HEALTHY
        self._is_running = False
        self._stop_event = asyncio.Event()

        # Deduplication tracking: in-memory bounded LRU set + persistent checkpoint
        self._processed_event_ids: Set[str] = set()
        self._recent_event_ids: deque[str] = deque(maxlen=self.config.max_history_event_ids)
        self.sop = sop or SharedOperationalPicture()
        self._load_checkpoint()

        # Subscription and task handles
        self._sub_ue: Optional[Any] = None
        self._sub_da: Optional[Any] = None
        self._sub_sh: Optional[Any] = None
        self._heartbeat_task: Optional[asyncio.Task] = None

    # -------------------------------------------------------------------------
    # Checkpoint and Deduplication Management
    # -------------------------------------------------------------------------

    def _load_checkpoint(self) -> None:
        """Load previously processed event IDs and stream version from persistent checkpoint."""
        ckpt = Path(self.config.checkpoint_path)
        if ckpt.exists():
            try:
                data = json.loads(ckpt.read_text(encoding="utf-8"))
                self.sop.stream_version = int(data.get("stream_version", self.sop.stream_version))
                ids = data.get("processed_event_ids", [])
                for eid in ids[-self.config.max_history_event_ids:]:
                    self._processed_event_ids.add(eid)
                    self._recent_event_ids.append(eid)
                logger.info(
                    "Loaded checkpoint from %s (stream_version=%d, %d events)",
                    ckpt, self.sop.stream_version, len(ids)
                )
            except Exception as exc:
                logger.warning("Failed to load checkpoint from %s (%s). Starting clean.", ckpt, exc)

    def _save_checkpoint(self) -> None:
        """Atomically persist processed event IDs and stream version to checkpoint file."""
        ckpt = Path(self.config.checkpoint_path)
        ckpt.parent.mkdir(parents=True, exist_ok=True)
        tmp = ckpt.with_suffix(".tmp")
        payload = {
            "version": "1.0.0",
            "service_id": self.config.service_id,
            "saved_at": now_iso(),
            "stream_version": self.sop.stream_version,
            "active_tracks_count": len(self.sop.tracks),
            "active_alerts_count": len(self.sop.alerts),
            "registered_sensors_count": len(self.sop.sensors),
            "processed_event_ids": list(self._recent_event_ids),
            "telemetry": self.telemetry.to_dict(),
        }
        try:
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(ckpt)
        except Exception as exc:
            logger.warning("Failed to persist checkpoint to %s: %s", ckpt, exc)

    def _record_processed_event(self, event_id: str) -> None:
        """Record an event_id in the deduplication cache."""
        if event_id not in self._processed_event_ids:
            if len(self._recent_event_ids) >= self.config.max_history_event_ids:
                oldest = self._recent_event_ids.popleft()
                self._processed_event_ids.discard(oldest)
            self._processed_event_ids.add(event_id)
            self._recent_event_ids.append(event_id)

    # -------------------------------------------------------------------------
    # Core Pipeline: Processing UnitEvents (Tracks)
    # -------------------------------------------------------------------------

    async def process_unit_event(
        self,
        message: dict[str, Any],
        publish: bool = True,
    ) -> list[dict[str, Any]]:
        """Process a UnitEvent into the Shared Operational Picture and publish StateUpdate."""
        t0 = time.perf_counter()

        # Unpack envelope vs payload
        if "payload" in message and isinstance(message["payload"], dict):
            envelope = message
            payload = message["payload"]
            correlation_id = envelope.get("correlation_id") or payload.get("event_id")
            causation_id = envelope.get("message_id") or payload.get("event_id")
            run_id = envelope.get("run_id") or self.config.run_id
        else:
            envelope = {}
            payload = message
            correlation_id = payload.get("event_id")
            causation_id = payload.get("event_id")
            run_id = self.config.run_id

        event_id = str(payload.get("event_id", ""))
        track_id = str(payload.get("track_id", ""))
        if not event_id or not track_id:
            logger.warning("Received UnitEvent missing event_id or track_id: %s", payload)
            self.telemetry.malformed_messages += 1
            return []

        # Deduplication Gate
        if event_id in self._processed_event_ids:
            logger.debug("Duplicate UnitEvent event_id '%s' skipped.", event_id)
            self.telemetry.duplicate_events_skipped += 1
            return []

        # Execute SOP mutation
        state_update_payload, _ = self.sop.record_track(payload)
        self.telemetry.processed_unit_events += 1

        # Wrap in authoritative StateUpdate CommonMessageEnvelope
        state_envelope = build_envelope(
            message_type=MessageType.STATE_UPDATE,
            payload=state_update_payload,
            producer=self.config.producer_projector,
            run_id=run_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            validate=True,
        )

        produced_envelopes = [state_envelope]

        if publish:
            try:
                await self.bus.publish(
                    message=state_envelope,
                    validate=True,
                    subject=self.config.output_subject_state_update,
                )
                self.telemetry.published_state_updates += 1
                logger.debug(
                    "Published StateUpdate (Track: %s, v%d) to '%s'",
                    track_id, self.sop.stream_version, self.config.output_subject_state_update
                )
            except Exception as pub_err:
                self.telemetry.publish_errors += 1
                logger.error("Failed to publish StateUpdate for track %s: %s", track_id, pub_err)
                raise

        self._record_processed_event(event_id)
        self._save_checkpoint()

        lat_ms = (time.perf_counter() - t0) * 1000.0
        self.telemetry.latencies.append(lat_ms)
        if len(self.telemetry.latencies) > 1000:
            self.telemetry.latencies.pop(0)

        return produced_envelopes

    # -------------------------------------------------------------------------
    # Core Pipeline: Processing DomainAlerts (Alerts)
    # -------------------------------------------------------------------------

    async def process_domain_alert(
        self,
        message: dict[str, Any],
        publish: bool = True,
    ) -> list[dict[str, Any]]:
        """Process a DomainAlert into the Shared Operational Picture and publish StateUpdate."""
        t0 = time.perf_counter()

        if "payload" in message and isinstance(message["payload"], dict):
            envelope = message
            payload = message["payload"]
            correlation_id = envelope.get("correlation_id") or payload.get("alert_id")
            causation_id = envelope.get("message_id") or payload.get("alert_id")
            run_id = envelope.get("run_id") or self.config.run_id
        else:
            envelope = {}
            payload = message
            correlation_id = payload.get("alert_id")
            causation_id = payload.get("alert_id")
            run_id = self.config.run_id

        alert_id = str(payload.get("alert_id", ""))
        if not alert_id:
            logger.warning("Received DomainAlert missing alert_id: %s", payload)
            self.telemetry.malformed_messages += 1
            return []

        # Deduplication Gate (using message_id or alert_id + status hash)
        unique_key = f"{envelope.get('message_id', alert_id)}:{payload.get('status', 'ACTIVE')}"
        if unique_key in self._processed_event_ids:
            logger.debug("Duplicate DomainAlert key '%s' skipped.", unique_key)
            self.telemetry.duplicate_events_skipped += 1
            return []

        # Execute SOP mutation
        state_update_payload, _ = self.sop.record_alert(payload)
        self.telemetry.processed_domain_alerts += 1

        state_envelope = build_envelope(
            message_type=MessageType.STATE_UPDATE,
            payload=state_update_payload,
            producer=self.config.producer_projector,
            run_id=run_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            validate=True,
        )

        produced_envelopes = [state_envelope]

        if publish:
            try:
                await self.bus.publish(
                    message=state_envelope,
                    validate=True,
                    subject=self.config.output_subject_state_update,
                )
                self.telemetry.published_state_updates += 1
                logger.info(
                    "Published StateUpdate (Alert: %s, risk: %s, v%d) to '%s'",
                    alert_id, payload.get("risk_level"), self.sop.stream_version,
                    self.config.output_subject_state_update
                )
            except Exception as pub_err:
                self.telemetry.publish_errors += 1
                logger.error("Failed to publish StateUpdate for alert %s: %s", alert_id, pub_err)
                raise

        self._record_processed_event(unique_key)
        self._save_checkpoint()

        lat_ms = (time.perf_counter() - t0) * 1000.0
        self.telemetry.latencies.append(lat_ms)
        if len(self.telemetry.latencies) > 1000:
            self.telemetry.latencies.pop(0)

        return produced_envelopes

    # -------------------------------------------------------------------------
    # Core Pipeline: Processing SourceHealth (Sensors)
    # -------------------------------------------------------------------------

    async def process_source_health(
        self,
        message: dict[str, Any],
        publish: bool = True,
    ) -> list[dict[str, Any]]:
        """Process SourceHealth into the Shared Operational Picture and publish StateUpdate."""
        t0 = time.perf_counter()

        if "payload" in message and isinstance(message["payload"], dict):
            envelope = message
            payload = message["payload"]
            correlation_id = envelope.get("correlation_id") or payload.get("event_id")
            causation_id = envelope.get("message_id") or payload.get("event_id")
            run_id = envelope.get("run_id") or self.config.run_id
        else:
            envelope = {}
            payload = message
            correlation_id = payload.get("event_id")
            causation_id = payload.get("event_id")
            run_id = self.config.run_id

        source_id = str(payload.get("source_id", ""))
        event_id = str(payload.get("event_id", ""))
        if not source_id or not event_id:
            logger.warning("Received SourceHealth missing source_id or event_id: %s", payload)
            self.telemetry.malformed_messages += 1
            return []

        if event_id in self._processed_event_ids:
            logger.debug("Duplicate SourceHealth event_id '%s' skipped.", event_id)
            self.telemetry.duplicate_events_skipped += 1
            return []

        state_update_payload, _ = self.sop.record_sensor(payload)
        self.telemetry.processed_source_health += 1

        state_envelope = build_envelope(
            message_type=MessageType.STATE_UPDATE,
            payload=state_update_payload,
            producer=self.config.producer_projector,
            run_id=run_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            validate=True,
        )

        produced_envelopes = [state_envelope]

        if publish:
            try:
                await self.bus.publish(
                    message=state_envelope,
                    validate=True,
                    subject=self.config.output_subject_state_update,
                )
                self.telemetry.published_state_updates += 1
            except Exception as pub_err:
                self.telemetry.publish_errors += 1
                logger.error("Failed to publish StateUpdate for sensor %s: %s", source_id, pub_err)
                raise

        self._record_processed_event(event_id)
        self._save_checkpoint()

        lat_ms = (time.perf_counter() - t0) * 1000.0
        self.telemetry.latencies.append(lat_ms)
        if len(self.telemetry.latencies) > 1000:
            self.telemetry.latencies.pop(0)

        return produced_envelopes

    # -------------------------------------------------------------------------
    # Human-in-the-Loop Decision Support (Module 5 Producer Role)
    # -------------------------------------------------------------------------

    async def record_operator_decision(
        self,
        recommendation_id: str,
        evidence_hash: str,
        operator_id: str,
        role: str,
        decision: str,
        reason: str = "",
        decision_id: Optional[str] = None,
        signed_at: Optional[str] = None,
        run_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None,
        publish: bool = True,
    ) -> Tuple[dict[str, Any], dict[str, Any]]:
        """Record an authentic human operator approval decision and publish to NATS JetStream.

        Note on Module 4 Isolation:
        In accordance with Step 4 instructions, this method is invoked ONLY when an explicit
        human operator action is committed. It NEVER fabricates recommendations or simulates
        automated decisions in background loops.

        Returns:
            Tuple of (ApprovalDecision envelope, StateUpdate envelope).
        """
        d_id = decision_id or str(uuid.uuid4())
        sig_time = signed_at or now_iso()
        active_run_id = run_id or self.config.run_id
        corr_id = correlation_id or d_id
        cause_id = causation_id or recommendation_id

        decision_payload = {
            "decision_id": d_id,
            "recommendation_id": recommendation_id,
            "evidence_hash": evidence_hash,
            "operator_id": operator_id,
            "role": role,
            "decision": decision.upper(),
            "reason": reason,
            "signed_at": sig_time,
        }

        # 1. Build and validate ApprovalDecision envelope (Producer: Module 5)
        decision_envelope = build_envelope(
            message_type=MessageType.APPROVAL_DECISION,
            payload=decision_payload,
            producer=self.config.producer_decision,
            run_id=active_run_id,
            correlation_id=corr_id,
            causation_id=cause_id,
            validate=True,
        )

        # 2. Mutate SOP state and generate StateUpdate
        state_update_payload, _ = self.sop.record_decision(decision_payload)
        state_envelope = build_envelope(
            message_type=MessageType.STATE_UPDATE,
            payload=state_update_payload,
            producer=self.config.producer_projector,
            run_id=active_run_id,
            correlation_id=corr_id,
            causation_id=d_id,
            validate=True,
        )

        if publish:
            await self.bus.publish(
                message=decision_envelope,
                validate=True,
                subject=self.config.output_subject_approval_decision,
            )
            self.telemetry.published_approval_decisions += 1

            await self.bus.publish(
                message=state_envelope,
                validate=True,
                subject=self.config.output_subject_state_update,
            )
            self.telemetry.published_state_updates += 1

            logger.info(
                "Operator decision committed: id='%s', rec='%s', decision='%s' by %s",
                d_id, recommendation_id, decision, operator_id
            )

        self._save_checkpoint()
        return decision_envelope, state_envelope

    # -------------------------------------------------------------------------
    # NATS JetStream Consumer and Subscription Handlers
    # -------------------------------------------------------------------------

    async def connect_and_prepare(self) -> None:
        """Connect to NATS and ensure the stream exists."""
        if not self.bus.is_connected:
            await self.bus.connect()
        try:
            await self.bus.js.stream_info(self.config.stream_name)
        except Exception:
            await self.bus.ensure_stream(stream_name=self.config.stream_name)

    async def _unit_event_handler(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Handle incoming UnitEvent messages with manual ACK."""
        event_id = decoded.get("payload", {}).get("event_id") if isinstance(decoded.get("payload"), dict) else decoded.get("event_id")
        try:
            await self.process_unit_event(decoded, publish=True)
            await raw_msg.ack()
        except ContractValidationError as cve:
            logger.warning("Contract validation error on UnitEvent (%s): %s", event_id, cve)
            self.telemetry.malformed_messages += 1
            await raw_msg.ack()
        except Exception as exc:
            logger.error("Error processing UnitEvent (%s): %s", event_id, exc)
            self.telemetry.processing_errors += 1
            try:
                await raw_msg.nak()
            except Exception:
                pass

    async def _domain_alert_handler(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Handle incoming DomainAlert messages with manual ACK."""
        alert_id = decoded.get("payload", {}).get("alert_id") if isinstance(decoded.get("payload"), dict) else decoded.get("alert_id")
        try:
            await self.process_domain_alert(decoded, publish=True)
            await raw_msg.ack()
        except ContractValidationError as cve:
            logger.warning("Contract validation error on DomainAlert (%s): %s", alert_id, cve)
            self.telemetry.malformed_messages += 1
            await raw_msg.ack()
        except Exception as exc:
            logger.error("Error processing DomainAlert (%s): %s", alert_id, exc)
            self.telemetry.processing_errors += 1
            try:
                await raw_msg.nak()
            except Exception:
                pass

    async def _source_health_handler(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Handle incoming SourceHealth messages with manual ACK."""
        source_id = decoded.get("payload", {}).get("source_id") if isinstance(decoded.get("payload"), dict) else decoded.get("source_id")
        try:
            await self.process_source_health(decoded, publish=True)
            await raw_msg.ack()
        except ContractValidationError as cve:
            logger.warning("Contract validation error on SourceHealth (%s): %s", source_id, cve)
            self.telemetry.malformed_messages += 1
            await raw_msg.ack()
        except Exception as exc:
            logger.error("Error processing SourceHealth (%s): %s", source_id, exc)
            self.telemetry.processing_errors += 1
            try:
                await raw_msg.nak()
            except Exception:
                pass

    async def start_consumer(self) -> Tuple[Any, Any, Any]:
        """Start push consumer subscriptions on UnitEvent, DomainAlert, and SourceHealth."""
        await self.connect_and_prepare()

        logger.info("Subscribing to '%s' with consumer '%s'...", self.config.input_subject_unit_event, self.config.consumer_name_ue)
        sub_ue = await self.bus.subscribe(
            subject=self.config.input_subject_unit_event,
            callback=self._unit_event_handler,
            durable=self.config.consumer_name_ue,
            validate_received=True,
            manual_ack=True,
        )
        self._sub_ue = sub_ue

        logger.info("Subscribing to '%s' with consumer '%s'...", self.config.input_subject_domain_alert, self.config.consumer_name_da)
        sub_da = await self.bus.subscribe(
            subject=self.config.input_subject_domain_alert,
            callback=self._domain_alert_handler,
            durable=self.config.consumer_name_da,
            validate_received=True,
            manual_ack=True,
        )
        self._sub_da = sub_da

        logger.info("Subscribing to '%s' with consumer '%s'...", self.config.input_subject_source_health, self.config.consumer_name_sh)
        sub_sh = await self.bus.subscribe(
            subject=self.config.input_subject_source_health,
            callback=self._source_health_handler,
            durable=self.config.consumer_name_sh,
            validate_received=True,
            manual_ack=True,
        )
        self._sub_sh = sub_sh

        self._is_running = True
        return sub_ue, sub_da, sub_sh

    async def process_batch_domain_alerts(
        self, batch_size: int = 10, timeout: float = 2.0
    ) -> list[dict[str, Any]]:
        """Fetch and process a discrete batch of DomainAlert messages (pull mode)."""
        await self.connect_and_prepare()

        raw_messages = await self.bus.fetch_messages(
            subject=self.config.input_subject_domain_alert,
            durable=self.config.consumer_name_da,
            stream_name=self.config.stream_name,
            batch=batch_size,
            timeout=timeout,
            validate_received=True,
            ack=False,
        )

        all_published = []
        for msg in raw_messages:
            updates = await self.process_domain_alert(msg, publish=True)
            all_published.extend(updates)

        return all_published

    async def process_batch_unit_events(
        self, batch_size: int = 10, timeout: float = 2.0
    ) -> list[dict[str, Any]]:
        """Fetch and process a discrete batch of UnitEvent messages (pull mode)."""
        await self.connect_and_prepare()

        raw_messages = await self.bus.fetch_messages(
            subject=self.config.input_subject_unit_event,
            durable=self.config.consumer_name_ue,
            stream_name=self.config.stream_name,
            batch=batch_size,
            timeout=timeout,
            validate_received=True,
            ack=False,
        )

        all_published = []
        for msg in raw_messages:
            updates = await self.process_unit_event(msg, publish=True)
            all_published.extend(updates)

        return all_published

    # -------------------------------------------------------------------------
    # Health Reporting & Lifecycle
    # -------------------------------------------------------------------------

    def get_health_details(self) -> dict[str, Any]:
        """Produce structured telemetry dictionary matching ServiceHealth details schema."""
        return {
            "active_tracks_count": len(self.sop.tracks),
            "active_alerts_count": len(self.sop.alerts),
            "registered_sensors_count": len(self.sop.sensors),
            "stream_version": self.sop.stream_version,
            "module4_status": self.sop.module4_status,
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
            producer=self.config.producer_health,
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

    def start_background_tasks(self) -> None:
        """Start the background heartbeat task."""
        if self._heartbeat_task is None or self._heartbeat_task.done():
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    async def run_continuous(self) -> None:
        """Run continuous event-driven processing loop until stopped."""
        await self.start_consumer()
        self.start_background_tasks()
        logger.info("Module 5 Adapter running in continuous mode. Waiting for events...")
        await self._stop_event.wait()

    def stop(self) -> None:
        """Signal adapter shutdown."""
        logger.info("Module 5 Adapter stop signaled.")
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

        try:
            if self.bus.is_connected:
                await self.publish_health(state="stopped")
        except Exception:
            pass

        self._save_checkpoint()

        if self._owns_bus and self.bus.is_connected:
            await self.bus.close()
        logger.info("Module 5 Adapter closed cleanly.")

    async def __aenter__(self) -> "Module5Adapter":
        await self.connect_and_prepare()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

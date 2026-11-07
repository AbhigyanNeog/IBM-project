"""Module 4 (Approval Service / Central AI) Integration Adapter for Module 6.

Bridges Module 4's real approval service to the NATS JetStream integration bus:
1. DomainAlert Ingestion: Subscribes to 'hev.v1.domain.alert' from Module 3.
2. Recommendation Production: Generates ranked, deterministic, non-executable
   recommendation proposals and publishes them to 'hev.v1.recommendation'
   (producer="Module 4") under frozen schema v1/recommendation.json.
3. ApprovalDecision Ingestion: Subscribes to 'hev.v1.approval.decision' from Module 5.
4. Validation & State Machine: Enforces 14 validation requirements (identity, evidence
   hash matching, configurable RBAC role authorization, expiry, replay prevention,
   and deterministic state machine transitions).
5. Cryptographic Audit Ledger: Logs all decision attempts (both accepted and rejected)
   into an append-only, tamper-evident hash chain.
6. DecisionStatus Emission: Publishes status transitions with cryptographic audit references
   to 'hev.v1.decision.status' (producer="Module 4") under frozen schema v1/decision_status.json.
7. ServiceHealth Telemetry: Reports continuous operational health to Module 6 aggregator.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
import uuid

# Ensure Module 4 is importable
def _find_module4_dir() -> Path:
    explicit_m4 = os.environ.get("MODULE4_DIR")
    if explicit_m4 and Path(explicit_m4).exists():
        return Path(explicit_m4)
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and (Path(env_root) / "Module 4" / "services" / "approval").exists():
        return Path(env_root) / "Module 4"
    if env_root and (Path(env_root) / "services" / "approval").exists():
        return Path(env_root)
    current = Path(__file__).resolve()
    for parent in current.parents:
        m4 = parent / "Module 4"
        if m4.exists() and (m4 / "services" / "approval").exists():
            return m4
    for candidate in [Path("E:/IBM project"), current.parents[3].parent / "IBM project"]:
        if candidate.exists() and (candidate / "Module 4" / "services" / "approval").exists():
            return candidate / "Module 4"
    return current.parents[3] / "Module 4"

MODULE4_DIR = _find_module4_dir()
if str(MODULE4_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE4_DIR))

from services.approval.audit import (
    AuditEntry,
    AuditLedger,
    AuditVerificationResult,
    verify_audit_ledger,
)
from services.approval.auth import (
    ConfigurableAuthorizationPolicy,
    RolePermission,
)
from services.approval.contracts import (
    AllowedAction,
    ApprovalDecision as M4ApprovalDecision,
    DecisionStatus as M4DecisionStatus,
    DecisionType,
    DomainAlert as M4DomainAlert,
    EventEnvelope as M4EventEnvelope,
    Recommendation as M4Recommendation,
    RecommendationStatus,
)
from services.approval.engine import (
    ResourceConstraints,
    rank_and_generate_recommendation,
)
from services.approval.evidence import compute_evidence_hash
from services.approval.invalidation import (
    InvalidationDetector,
    InvalidationRecord,
    InvalidationResult,
)
from services.approval.service import ApprovalService
from services.approval.validator import (
    ApprovalValidator,
    ValidationResult,
)

from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.health import HealthState, normalize_health_state
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType, get_topic, is_valid_subject
from module6.validator import validate_message

logger = logging.getLogger(__name__)


def _find_workspace_root() -> Path:
    """Locate the workspace root directory containing 'Module 4' and 'Module-6'."""
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and (Path(env_root) / "Module 4").exists():
        return Path(env_root)
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "Module 4").exists():
            return parent
    for candidate in [Path("E:/IBM project"), current.parents[3].parent / "IBM project"]:
        if candidate.exists() and (candidate / "Module 4").exists():
            return candidate
    return current.parents[3]


WORKSPACE_ROOT = _find_workspace_root()
DEFAULT_CHECKPOINT_PATH = (
    WORKSPACE_ROOT / "Module-6" / "data" / "checkpoints" / "module4_adapter_checkpoint.json"
)


def now_iso() -> str:
    """Return UTC ISO 8601 string ending in Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# Standard role permissions for Command and Control operational roles
DEFAULT_ROLE_PERMISSIONS: dict[str, RolePermission] = {
    "COMMAND_DIRECTOR": RolePermission(can_approve=True, can_reject=True),
    "COMMANDER": RolePermission(can_approve=True, can_reject=True),
    "SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
    "DUTY_OFFICER": RolePermission(can_approve=True, can_reject=True),
    "AUTHORIZED_OPERATOR": RolePermission(can_approve=True, can_reject=True),
    "OPERATOR": RolePermission(can_approve=True, can_reject=True),
    "SECURITY_SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
    "READ_ONLY_OBSERVER": RolePermission(can_approve=False, can_reject=False),
}


@dataclass
class Module4AdapterConfig:
    """Runtime configuration for the Module 4 Integration Adapter."""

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
    input_subject_domain_alert: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_INPUT_DOMAIN_ALERT_SUBJECT", "hev.v1.domain.alert"
        )
    )
    input_subject_approval_decision: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_INPUT_APPROVAL_DECISION_SUBJECT", "hev.v1.approval.decision"
        )
    )
    output_subject_recommendation: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_OUTPUT_RECOMMENDATION_SUBJECT", "hev.v1.recommendation"
        )
    )
    output_subject_decision_status: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_OUTPUT_DECISION_STATUS_SUBJECT", "hev.v1.decision.status"
        )
    )
    output_subject_approval_decision: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_OUTPUT_APPROVAL_DECISION_SUBJECT", "hev.v1.approval.decision"
        )
    )
    health_subject: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_HEALTH_SUBJECT", "hev.v1.service.health"
        )
    )
    consumer_name_da: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_CONSUMER_NAME_DA", "module4_approval_processor_da"
        )
    )
    consumer_name_ad: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_CONSUMER_NAME_AD", "module4_approval_processor_ad"
        )
    )
    consumer_name_domain_alert: Optional[str] = None
    consumer_name_approval_decision: Optional[str] = None
    service_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_SERVICE_ID", "services/approval-service"
        )
    )
    producer_recommendation: str = "Module 4"
    producer_decision_status: str = "Module 4"
    producer_approval_decision: str = "Module 5"
    producer_health: str = "Module 4"
    policy_version: str = "1.0.0"
    auth_policy: Optional[ConfigurableAuthorizationPolicy] = None
    constraints: Optional[ResourceConstraints] = None
    run_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE4_RUN_ID", f"run-m4-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
    )
    checkpoint_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE4_CHECKPOINT_PATH", str(DEFAULT_CHECKPOINT_PATH))
        )
    )
    max_history_event_ids: int = 10000
    health_interval: float = 10.0
    log_level: str = field(
        default_factory=lambda: os.environ.get("MODULE4_LOG_LEVEL", "INFO")
    )
    module4_dir: Path = field(default_factory=lambda: MODULE4_DIR)
    workspace_root: Path = field(default_factory=lambda: WORKSPACE_ROOT)

    def __post_init__(self) -> None:
        if self.consumer_name_domain_alert is not None:
            self.consumer_name_da = self.consumer_name_domain_alert
        if self.consumer_name_approval_decision is not None:
            self.consumer_name_ad = self.consumer_name_approval_decision
        if self.auth_policy is None:
            self.auth_policy = ConfigurableAuthorizationPolicy(
                role_permissions=DEFAULT_ROLE_PERMISSIONS,
                default_allow=False,
            )
        if self.constraints is None:
            self.constraints = ResourceConstraints()


@dataclass
class Module4Telemetry:
    """Execution telemetry for Module 4 Adapter."""

    processed_domain_alerts: int = 0
    published_recommendations: int = 0
    processed_approval_decisions: int = 0
    published_decision_statuses: int = 0
    duplicate_events_skipped: int = 0
    malformed_messages: int = 0
    publish_errors: int = 0
    processing_errors: int = 0
    unauthorized_attempts: int = 0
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
        total = self.processed_domain_alerts + self.processed_approval_decisions
        return round(total / up, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "processed_domain_alerts": self.processed_domain_alerts,
            "published_recommendations": self.published_recommendations,
            "processed_approval_decisions": self.processed_approval_decisions,
            "published_decision_statuses": self.published_decision_statuses,
            "duplicate_events_skipped": self.duplicate_events_skipped,
            "malformed_messages": self.malformed_messages,
            "publish_errors": self.publish_errors,
            "processing_errors": self.processing_errors,
            "unauthorized_attempts": self.unauthorized_attempts,
            "latency_p50_ms": self.latency_p50_ms,
            "latency_p95_ms": self.latency_p95_ms,
            "throughput_eps": self.throughput_eps,
            "uptime_seconds": self.uptime_seconds,
        }


class Module4Adapter:
    """NATS JetStream Integration Adapter for Module 4 (Approval Service)."""

    def __init__(
        self,
        config: Optional[Module4AdapterConfig] = None,
        bus: Optional[NatsBus] = None,
        service: Optional[ApprovalService] = None,
    ) -> None:
        self.config = config or Module4AdapterConfig()
        self.bus = bus or NatsBus(
            servers=self.config.nats_url,
            name=f"module4-approval-bus-{uuid.uuid4().hex[:6]}",
        )

        # Initialize Real Module 4 Approval Service
        self.service = service or ApprovalService(
            auth_policy=self.config.auth_policy,
            policy_version=self.config.policy_version,
            producer_id=self.config.service_id,
            constraints=self.config.constraints,
        )

        # Telemetry and state tracking
        self.telemetry = Module4Telemetry()
        self._current_state = HealthState.HEALTHY
        self._is_running = False
        self._stop_event = asyncio.Event()

        # Deduplication tracking: in-memory bounded LRU set + persistent checkpoint
        self._processed_event_ids: Set[str] = set()
        self._recent_event_ids: deque[str] = deque(maxlen=self.config.max_history_event_ids)
        self._load_checkpoint()

        # Subscription and task handles
        self._sub_da: Optional[Any] = None
        self._sub_ad: Optional[Any] = None
        self._heartbeat_task: Optional[asyncio.Task] = None

    # -------------------------------------------------------------------------
    # Checkpoint and Deduplication Management
    # -------------------------------------------------------------------------

    def _load_checkpoint(self) -> None:
        """Load previously processed event IDs and active recommendations from checkpoint."""
        ckpt = Path(self.config.checkpoint_path)
        if ckpt.exists():
            try:
                data = json.loads(ckpt.read_text(encoding="utf-8"))
                ids = data.get("processed_event_ids", [])
                for eid in ids[-self.config.max_history_event_ids:]:
                    self._processed_event_ids.add(eid)
                    self._recent_event_ids.append(eid)

                # Restore stored recommendations if available
                stored_recs = data.get("recommendations", {})
                for r_id, r_data in stored_recs.items():
                    try:
                        self.service._recommendations[r_id] = M4Recommendation.from_dict(r_data)
                    except Exception:
                        pass

                # Restore stored audit ledger entries if available
                stored_audit = data.get("audit_entries", [])
                if stored_audit:
                    try:
                        loaded_entries = [AuditEntry(**e) for e in stored_audit]
                        self.service.audit_ledger = AuditLedger(loaded_entries)
                        for e in loaded_entries:
                            self.service.validator.processed_decision_ids.add(e.decision_id)
                        logger.info("Restored %d audit entries to AuditLedger", len(loaded_entries))
                    except Exception as err:
                        logger.warning("Failed to restore audit entries: %s", err)

                logger.info(
                    "Loaded checkpoint: %d event IDs, %d active recommendations, %d audit entries from %s",
                    len(self._processed_event_ids),
                    len(self.service._recommendations),
                    len(self.service.audit_ledger),
                    ckpt,
                )
            except Exception as exc:
                logger.warning("Failed to load checkpoint from %s (%s). Starting clean.", ckpt, exc)

    def _save_checkpoint(self) -> None:
        """Atomically persist processed event IDs, recommendations, and audit entries to checkpoint file."""
        ckpt = Path(self.config.checkpoint_path)
        ckpt.parent.mkdir(parents=True, exist_ok=True)
        tmp = ckpt.with_suffix(".tmp")
        payload = {
            "version": "1.0.0",
            "service_id": self.config.service_id,
            "saved_at": now_iso(),
            "processed_event_ids": list(self._recent_event_ids),
            "recommendations": {
                k: v.to_dict() for k, v in self.service._recommendations.items()
            },
            "audit_entries": [e.to_dict() for e in self.service.audit_ledger.entries],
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
    # Connection Lifecycle
    # -------------------------------------------------------------------------

    async def connect_and_prepare(self) -> None:
        """Connect NATS JetStream bus and ensure required stream exists."""
        if not self.bus.is_connected:
            await self.bus.connect()

        try:
            await self.bus.js.stream_info(self.config.stream_name)
        except Exception:
            logger.info("Ensuring stream '%s' is provisioned...", self.config.stream_name)
            await self.bus.ensure_stream(
                stream_name=self.config.stream_name,
            )

    # -------------------------------------------------------------------------
    # Message Ingestion & Processing
    # -------------------------------------------------------------------------

    async def process_domain_alert(
        self,
        message: dict[str, Any],
        publish: bool = True,
        reference_time_iso: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Process incoming DomainAlert envelope and produce a Recommendation envelope.

        CRITICAL INVARIANT:
        This generates a strictly non-executable recommendation proposal ('Pending Review').
        It never executes any operational action.
        """
        # 1. Unpack Envelope & Normalization
        if "payload" in message and isinstance(message["payload"], dict):
            envelope = message
            payload = message["payload"]
            correlation_id = str(envelope.get("correlation_id") or payload.get("alert_id") or uuid.uuid4())
            causation_id = str(envelope.get("message_id") or payload.get("alert_id") or uuid.uuid4())
            run_id = str(envelope.get("run_id") or self.config.run_id)
            msg_id = str(envelope.get("message_id") or uuid.uuid4())
        else:
            envelope = {}
            payload = message
            correlation_id = str(payload.get("alert_id") or uuid.uuid4())
            causation_id = str(payload.get("alert_id") or uuid.uuid4())
            run_id = str(self.config.run_id)
            msg_id = str(uuid.uuid4())

        alert_id = str(payload.get("alert_id", ""))
        if not alert_id:
            logger.warning("Received DomainAlert missing alert_id: %s", payload)
            self.telemetry.malformed_messages += 1
            return []

        # 2. Strict Schema Validation Gate
        if envelope:
            is_valid, errors = validate_message(envelope, raise_on_error=False)
            if not is_valid:
                self.telemetry.malformed_messages += 1
                logger.warning("Rejected malformed DomainAlert envelope: %s", errors)
                raise ContractValidationError(f"Invalid DomainAlert envelope: {errors}", errors)

        # 3. Deduplication Gate
        dedup_key = f"da:{alert_id}:{msg_id}"
        if dedup_key in self._processed_event_ids or alert_id in self._processed_event_ids:
            logger.debug("Duplicate DomainAlert '%s' skipped.", alert_id)
            self.telemetry.duplicate_events_skipped += 1
            return []

        # 4. Normalize missing_evidence for Module 4 contract compatibility
        norm_payload = dict(payload)
        missing_ev = norm_payload.get("missing_evidence", [])
        if isinstance(missing_ev, str):
            norm_payload["missing_evidence"] = [missing_ev] if missing_ev else []
        elif not isinstance(missing_ev, list):
            norm_payload["missing_evidence"] = []

        m4_envelope = M4EventEnvelope(
            message_id=msg_id,
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id=run_id,
            producer=envelope.get("producer", "Module 3"),
            produced_at=envelope.get("produced_at", now_iso()),
            correlation_id=correlation_id,
            causation_id=causation_id,
            payload=norm_payload,
        )

        # 5. Execute Real Module 4 Recommendation Generation
        t0 = time.perf_counter()
        try:
            out_env = self.service.process_domain_alert(
                m4_envelope,
                reference_time_iso=reference_time_iso,
            )
        except Exception as exc:
            self.telemetry.processing_errors += 1
            logger.error("Error in ApprovalService.process_domain_alert (%s): %s", alert_id, exc)
            raise

        lat_ms = (time.perf_counter() - t0) * 1000.0
        self.telemetry.latencies.append(lat_ms)
        if len(self.telemetry.latencies) > 1000:
            self.telemetry.latencies.pop(0)

        self.telemetry.processed_domain_alerts += 1

        rec_dict = dict(out_env.payload)

        # 6. Build and validate frozen Recommendation envelope (producer: "Module 4")
        rec_envelope = build_envelope(
            message_type=MessageType.RECOMMENDATION,
            payload=rec_dict,
            producer=self.config.producer_recommendation,
            run_id=run_id,
            correlation_id=correlation_id,
            causation_id=msg_id,
            validate=True,
        )

        # 7. Publish to NATS JetStream (if requested)
        if publish:
            try:
                await self.bus.publish(
                    message=rec_envelope,
                    validate=True,
                    subject=self.config.output_subject_recommendation,
                )
                self.telemetry.published_recommendations += 1
                logger.info(
                    "Published Recommendation '%s' (task: '%s', status: '%s') to '%s'",
                    rec_dict.get("recommendation_id"),
                    rec_dict.get("proposed_task"),
                    rec_dict.get("status"),
                    self.config.output_subject_recommendation,
                )
            except Exception as pub_err:
                self.telemetry.publish_errors += 1
                logger.error("Failed to publish Recommendation: %s", pub_err)
                raise

        # 8. Mark Processed & Commit Checkpoint
        self._record_processed_event(dedup_key)
        self._record_processed_event(alert_id)
        self._save_checkpoint()

        return [rec_envelope]

    async def process_approval_decision(
        self,
        message: dict[str, Any],
        publish: bool = True,
        reference_time_iso: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Process incoming human operator ApprovalDecision envelope and emit DecisionStatus.

        Enforces all 14 approval validation rules, logs decision attempts in the AuditLedger,
        and transitions state via the deterministic state machine.
        """
        # 1. Unpack Envelope & Normalization
        if "payload" in message and isinstance(message["payload"], dict):
            envelope = message
            payload = message["payload"]
            correlation_id = str(envelope.get("correlation_id") or payload.get("decision_id") or uuid.uuid4())
            causation_id = str(envelope.get("message_id") or payload.get("decision_id") or uuid.uuid4())
            run_id = str(envelope.get("run_id") or self.config.run_id)
            msg_id = str(envelope.get("message_id") or uuid.uuid4())
        else:
            envelope = {}
            payload = message
            correlation_id = str(payload.get("decision_id") or uuid.uuid4())
            causation_id = str(payload.get("decision_id") or uuid.uuid4())
            run_id = str(self.config.run_id)
            msg_id = str(uuid.uuid4())

        decision_id = str(payload.get("decision_id", ""))
        rec_id = str(payload.get("recommendation_id", ""))
        if not decision_id or not rec_id:
            logger.warning("Received ApprovalDecision missing decision_id or recommendation_id: %s", payload)
            self.telemetry.malformed_messages += 1
            return []

        # 2. Strict Schema Validation Gate
        if envelope:
            is_valid, errors = validate_message(envelope, raise_on_error=False)
            if not is_valid:
                self.telemetry.malformed_messages += 1
                logger.warning("Rejected malformed ApprovalDecision envelope: %s", errors)
                raise ContractValidationError(f"Invalid ApprovalDecision envelope: {errors}", errors)

        # 3. Deduplication Gate (Replay Prevention is also enforced in ApprovalValidator)
        dedup_key = f"ad:{decision_id}:{msg_id}"
        if dedup_key in self._processed_event_ids:
            logger.debug("Duplicate ApprovalDecision envelope '%s' skipped.", dedup_key)
            self.telemetry.duplicate_events_skipped += 1
            return []

        m4_envelope = M4EventEnvelope(
            message_id=msg_id,
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id=run_id,
            producer=envelope.get("producer", self.config.producer_approval_decision),
            produced_at=envelope.get("produced_at", now_iso()),
            correlation_id=correlation_id,
            causation_id=causation_id,
            payload=dict(payload),
        )

        # 4. Execute Real Module 4 Approval Validation & State Machine Transition
        t0 = time.perf_counter()
        try:
            out_env = self.service.process_approval_decision(
                m4_envelope,
                reference_time_iso=reference_time_iso,
            )
        except Exception as exc:
            self.telemetry.processing_errors += 1
            logger.error("Error in ApprovalService.process_approval_decision (%s): %s", decision_id, exc)
            raise

        lat_ms = (time.perf_counter() - t0) * 1000.0
        self.telemetry.latencies.append(lat_ms)
        if len(self.telemetry.latencies) > 1000:
            self.telemetry.latencies.pop(0)

        self.telemetry.processed_approval_decisions += 1

        status_dict = dict(out_env.payload)
        if "REJECTED" in status_dict.get("status", "").upper() or "UNAUTHORIZED" in status_dict.get("reason", "").upper():
            self.telemetry.unauthorized_attempts += 1

        # 5. Build and validate frozen DecisionStatus envelope (producer: "Module 4")
        status_envelope = build_envelope(
            message_type=MessageType.DECISION_STATUS,
            payload=status_dict,
            producer=self.config.producer_decision_status,
            run_id=run_id,
            correlation_id=correlation_id,
            causation_id=msg_id,
            validate=True,
        )

        # 6. Publish to NATS JetStream (if requested)
        if publish:
            try:
                await self.bus.publish(
                    message=status_envelope,
                    validate=True,
                    subject=self.config.output_subject_decision_status,
                )
                self.telemetry.published_decision_statuses += 1
                logger.info(
                    "Published DecisionStatus '%s' (rec: '%s', status: '%s', audit_ref: '%s...') to '%s'",
                    status_dict.get("event_id"),
                    status_dict.get("recommendation_id"),
                    status_dict.get("status"),
                    status_dict.get("audit_ref", "")[:24],
                    self.config.output_subject_decision_status,
                )
            except Exception as pub_err:
                self.telemetry.publish_errors += 1
                logger.error("Failed to publish DecisionStatus: %s", pub_err)
                raise

        # 7. Mark Processed & Commit Checkpoint
        self._record_processed_event(dedup_key)
        self._save_checkpoint()

        return [status_envelope]

    # -------------------------------------------------------------------------
    # Explicit Operator Decision Action Bridge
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
        """Record an authentic human operator approval decision and process it through the pipeline.

        CRITICAL CONTRACT RULES:
        - Producer of ApprovalDecision is 'Module 5' (per registry.json).
        - Producer of DecisionStatus is 'Module 4' (per registry.json).
        - ApprovalDecision is published ONLY when genuine operator parameters are supplied.
        - DecisionStatus is published upon completion of validation and audit recording.

        Returns:
            Tuple of (ApprovalDecision envelope, DecisionStatus envelope).
        """
        d_id = decision_id or f"DEC-{uuid.uuid4().hex[:12].upper()}"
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
            producer=self.config.producer_approval_decision,
            run_id=active_run_id,
            correlation_id=corr_id,
            causation_id=cause_id,
            validate=True,
        )

        # 2. Publish ApprovalDecision to NATS JetStream (if requested)
        if publish:
            await self.bus.publish(
                message=decision_envelope,
                validate=True,
                subject=self.config.output_subject_approval_decision,
            )

        # 3. Process the decision through Module 4 engine and emit DecisionStatus
        status_envelopes = await self.process_approval_decision(
            decision_envelope,
            publish=publish,
        )
        status_envelope = status_envelopes[0] if status_envelopes else {}

        return decision_envelope, status_envelope

    # -------------------------------------------------------------------------
    # Invalidation and Audit Support
    # -------------------------------------------------------------------------

    def check_and_apply_invalidation(
        self,
        recommendation_id: str,
        *,
        current_alerts: Optional[Sequence[M4DomainAlert]] = None,
        new_proposed_task: Optional[str] = None,
        new_rationale: Optional[str] = None,
        new_policy_version: Optional[str] = None,
        new_valid_until: Optional[str] = None,
        new_evidence_hash: Optional[str] = None,
        invalidated_at_iso: Optional[str] = None,
    ) -> InvalidationResult:
        """Evaluate if an approved recommendation has become invalid due to evidence/context drift."""
        result = self.service.check_and_apply_invalidation(
            recommendation_id=recommendation_id,
            current_alerts=current_alerts,
            new_proposed_task=new_proposed_task,
            new_rationale=new_rationale,
            new_policy_version=new_policy_version,
            new_valid_until=new_valid_until,
            new_evidence_hash=new_evidence_hash,
            invalidated_at_iso=invalidated_at_iso,
        )
        self._save_checkpoint()
        return result

    def reinitiate_review_cycle(self, recommendation_id: str) -> M4Recommendation:
        """Restart review cycle for an invalidated recommendation."""
        updated_rec = self.service.reinitiate_review_cycle(recommendation_id)
        self._save_checkpoint()
        return updated_rec

    def verify_audit(self) -> AuditVerificationResult:
        """Cryptographically verify the integrity of the audit ledger."""
        return self.service.verify_audit()

    # -------------------------------------------------------------------------
    # Health Reporting & Heartbeat
    # -------------------------------------------------------------------------

    def get_health_details(self) -> dict[str, Any]:
        """Produce structured telemetry dictionary matching ServiceHealth details schema."""
        audit_res = self.service.verify_audit()
        return {
            "active_recommendations_count": len(self.service._recommendations),
            "audit_ledger_entries": len(self.service.audit_ledger),
            "audit_integrity_verified": audit_res.is_valid,
            "policy_version": self.config.policy_version,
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

    # -------------------------------------------------------------------------
    # NATS Push Consumer Callbacks
    # -------------------------------------------------------------------------

    async def _domain_alert_handler(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Handle incoming DomainAlert messages with manual ACK/NAK."""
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

    async def _approval_decision_handler(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Handle incoming ApprovalDecision messages with manual ACK/NAK."""
        decision_id = decoded.get("payload", {}).get("decision_id") if isinstance(decoded.get("payload"), dict) else decoded.get("decision_id")
        try:
            await self.process_approval_decision(decoded, publish=True)
            await raw_msg.ack()
        except ContractValidationError as cve:
            logger.warning("Contract validation error on ApprovalDecision (%s): %s", decision_id, cve)
            self.telemetry.malformed_messages += 1
            await raw_msg.ack()
        except Exception as exc:
            logger.error("Error processing ApprovalDecision (%s): %s", decision_id, exc)
            self.telemetry.processing_errors += 1
            try:
                await raw_msg.nak()
            except Exception:
                pass

    async def start_consumer(self) -> Tuple[Any, Any]:
        """Start push consumer subscriptions on DomainAlert and ApprovalDecision."""
        await self.connect_and_prepare()

        logger.info(
            "Subscribing to '%s' with consumer '%s'...",
            self.config.input_subject_domain_alert,
            self.config.consumer_name_da,
        )
        self._sub_da = await self.bus.subscribe(
            subject=self.config.input_subject_domain_alert,
            callback=self._domain_alert_handler,
            durable=self.config.consumer_name_da,
            manual_ack=True,
            validate_received=False,
        )

        logger.info(
            "Subscribing to '%s' with consumer '%s'...",
            self.config.input_subject_approval_decision,
            self.config.consumer_name_ad,
        )
        self._sub_ad = await self.bus.subscribe(
            subject=self.config.input_subject_approval_decision,
            callback=self._approval_decision_handler,
            durable=self.config.consumer_name_ad,
            manual_ack=True,
            validate_received=False,
        )

        self._is_running = True
        self._stop_event.clear()
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        logger.info("Module 4 Integration Adapter consumers and heartbeat active.")
        return self._sub_da, self._sub_ad

    async def close(self) -> None:
        """Gracefully shut down all subscriptions, background tasks, and connections."""
        self._stop_event.set()
        self._is_running = False

        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

        for sub in (self._sub_da, self._sub_ad):
            if sub is not None:
                try:
                    await sub.unsubscribe()
                except Exception:
                    pass

        self._save_checkpoint()
        logger.info("Module 4 Integration Adapter closed cleanly.")

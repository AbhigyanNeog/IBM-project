"""Module 6 Service Health Reporting Component.

Enables individual modules and services to publish operational health reports over NATS
JetStream in compliance with the frozen v1 ServiceHealth message contract.
"""

from datetime import datetime, timezone
from enum import Enum
import logging
from typing import Any, Optional, Union
import uuid

from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.nats_bus import NatsBus
from module6.registry import MessageType, get_topic
from module6.validator import validate_message

logger = logging.getLogger(__name__)


class HealthState(str, Enum):
    """Standard application-level operational health states.

    Note: The frozen v1 ServiceHealth schema permits any non-empty string for the 'state'
    field. These standard values provide consistent semantics across modules.
    'stale' is an aggregator-level evaluation indicating missed reporting intervals.
    """

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"
    STALE = "stale"  # Aggregator interpretation for missed heartbeats


def normalize_health_state(state: Union[str, HealthState]) -> str:
    """Normalize health state input to lowercase string for consistent aggregation."""
    if isinstance(state, HealthState):
        return state.value
    raw = str(state).strip()
    lower = raw.lower()
    if lower in ("healthy", "degraded", "unhealthy", "unknown", "stale"):
        return lower
    return raw


class HealthReporter:
    """Publishes ServiceHealth reports over NATS JetStream according to the frozen v1 contract."""

    def __init__(
        self,
        bus: NatsBus,
        service_id: str,
        version: str = "1.0.0",
        default_details: Optional[Union[dict[str, Any], str]] = None,
        producer: Optional[str] = None,
        run_id: str = "health-run-001",
    ):
        """Initialize HealthReporter.

        Args:
            bus: Connected NatsBus instance for publishing.
            service_id: Unique identifier of the reporting module or service instance.
            version: Service version or git commit identifier.
            default_details: Optional default telemetry/details dict or text.
            producer: Common envelope producer identity (defaults to service_id).
            run_id: Active operational run identifier.
        """
        self.bus = bus
        self.service_id = str(service_id).strip()
        if not self.service_id:
            raise ValueError("HealthReporter requires a non-empty 'service_id'.")
        self.version = str(version).strip() or "1.0.0"
        self.default_details = default_details if default_details is not None else {"status": "NOMINAL"}
        self.producer = producer or self.service_id
        self.run_id = run_id
        self._reported_count = 0

    @property
    def reported_count(self) -> int:
        return self._reported_count

    def build_health_message(
        self,
        state: Union[str, HealthState] = HealthState.HEALTHY,
        service_id: Optional[str] = None,
        version: Optional[str] = None,
        details: Optional[Union[dict[str, Any], str]] = None,
        event_id: Optional[str] = None,
        checked_at: Optional[str] = None,
        run_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None,
        validate: bool = True,
    ) -> dict[str, Any]:
        """Construct a contract-compliant ServiceHealth message dictionary.

        Args:
            state: Operational state ('healthy', 'degraded', 'unhealthy', 'unknown').
            service_id: Service identifier override (defaults to self.service_id).
            version: Version string override (defaults to self.version).
            details: Telemetry payload or diagnostic text (defaults to self.default_details).
            event_id: Unique event ID override (auto-generated if omitted).
            checked_at: UTC ISO-8601 timestamp (auto-generated if omitted).
            run_id: Run ID override.
            correlation_id: Tracing correlation ID.
            causation_id: Parent causation ID.
            validate: Whether to validate against JSON schemas before returning.

        Returns:
            Complete common message envelope dictionary with ServiceHealth payload.
        """
        effective_service_id = service_id or self.service_id
        effective_version = version or self.version
        effective_state = normalize_health_state(state)
        effective_details = details if details is not None else self.default_details
        effective_event_id = event_id or f"shl-{uuid.uuid4().hex[:12]}"
        effective_checked_at = checked_at or datetime.now(timezone.utc).isoformat()
        effective_run_id = run_id or self.run_id

        payload = {
            "event_id": effective_event_id,
            "service_id": effective_service_id,
            "state": effective_state,
            "version": effective_version,
            "checked_at": effective_checked_at,
            "details": effective_details,
        }

        # Build envelope using existing builder
        message = build_envelope(
            message_type=MessageType.SERVICE_HEALTH,
            payload=payload,
            producer=self.producer,
            run_id=effective_run_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            validate=validate,
        )
        return message

    async def report(
        self,
        state: Union[str, HealthState] = HealthState.HEALTHY,
        service_id: Optional[str] = None,
        version: Optional[str] = None,
        details: Optional[Union[dict[str, Any], str]] = None,
        event_id: Optional[str] = None,
        checked_at: Optional[str] = None,
        run_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None,
        validate: bool = True,
        timeout: float = 5.0,
    ) -> tuple[dict[str, Any], Any]:
        """Construct, validate, and publish a ServiceHealth report to NATS JetStream.

        Args:
            state: Current health state ('healthy', 'degraded', 'unhealthy', etc.).
            service_id: Service ID override.
            version: Version string override.
            details: Details payload override.
            event_id: Event ID override.
            checked_at: Timestamp override.
            run_id: Run ID override.
            correlation_id: Tracing correlation ID.
            causation_id: Causation ID.
            validate: Validate against contract schemas before publishing.
            timeout: Publish ack timeout in seconds.

        Returns:
            Tuple of (message_dict, pub_ack).

        Raises:
            ConnectionError: If bus is not connected.
            ContractValidationError: If message fails contract schema validation.
        """
        if self.bus is None or not self.bus.is_connected:
            raise ConnectionError("HealthReporter requires a connected NatsBus instance.")

        message = self.build_health_message(
            state=state,
            service_id=service_id,
            version=version,
            details=details,
            event_id=event_id,
            checked_at=checked_at,
            run_id=run_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            validate=validate,
        )

        # Subject resolved via Topic Registry
        target_subject = get_topic(MessageType.SERVICE_HEALTH)
        ack = await self.bus.publish(
            message=message,
            validate=validate,
            subject=target_subject,
            timeout=timeout,
        )
        self._reported_count += 1
        logger.debug(
            "ServiceHealth published for %s [state=%s, seq=%s]",
            message["payload"]["service_id"],
            message["payload"]["state"],
            getattr(ack, "seq", None),
        )
        return message, ack

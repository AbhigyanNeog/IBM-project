"""Local typed data contracts for Module 4 (Approval Service).

These local models reflect the authoritative Module 4 specifications and the
common event envelope. When the shared contracts package becomes available across
the project, these models can be adapted or substituted without altering
core Module 4 business logic.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, List, Optional


class AllowedAction(str, Enum):
    """The four benign actions permitted in the prototype."""
    INSPECT_AREA = "inspect area"
    VERIFY_EQUIPMENT = "verify equipment"
    REQUEST_ANOTHER_OBSERVATION = "request another observation"
    DISMISS_ALERT = "dismiss alert"

    @classmethod
    def values(cls) -> set[str]:
        return {item.value for item in cls}


class AlertStatus(str, Enum):
    """Lifecycle states of upstream DomainAlert (Module 3)."""
    ACTIVE = "ACTIVE"
    DOWNGRADED = "DOWNGRADED"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"

    @classmethod
    def values(cls) -> set[str]:
        return {item.value for item in cls}


class RecommendationStatus(str, Enum):
    """Lifecycle states of a Recommendation."""
    DRAFT = "Draft"
    PENDING_REVIEW = "Pending Review"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    EXPIRED = "Expired"
    INVALIDATED = "Invalidated"
    COMPLETED = "Completed"

    @classmethod
    def values(cls) -> set[str]:
        return {item.value for item in cls}


class DecisionType(str, Enum):
    """Permitted human approval decisions."""
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"

    @classmethod
    def values(cls) -> set[str]:
        return {item.value for item in cls}


class ServiceHealthState(str, Enum):
    """Lifecycle states for ServiceHealth matching service_health.schema.json."""
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNHEALTHY = "UNHEALTHY"
    STARTING = "STARTING"

    @classmethod
    def values(cls) -> set[str]:
        return {item.value for item in cls}


@dataclass(frozen=True)
class DomainAlert:
    """Module 3 incoming alert contract with full upstream schema alignment.

    Preserves the authoritative seven core fields while supporting the extended
    Module 3 fields (fusion_run_id, primary_class, zone, risk_score,
    contradicting_event_ids, participating_sources, spatial_estimate,
    evidence_hash, created_at, status) and unknown extra fields without loss.
    """
    # 7 Core fields (kept in exact positional order for 100% backward compatibility)
    alert_id: str
    supporting_event_ids: list[str]
    risk_level: str
    confidence: float
    explanation: str
    missing_evidence: list[str]
    valid_until: str

    # Upstream Module 3 extended fields (optional with backward-compatible defaults)
    fusion_run_id: Optional[str] = None
    primary_class: Optional[str] = None
    zone: Optional[str] = None
    risk_score: Optional[float] = None
    contradicting_event_ids: Optional[list[str]] = None
    participating_sources: Optional[list[str]] = None
    spatial_estimate: Optional[dict[str, Any]] = None
    evidence_hash: Optional[str] = None
    created_at: Optional[str] = None
    status: Optional[str] = None
    extra_fields: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize DomainAlert to dictionary preserving all present fields losslessly."""
        result: dict[str, Any] = {
            "alert_id": self.alert_id,
            "supporting_event_ids": list(self.supporting_event_ids),
            "risk_level": self.risk_level,
            "confidence": self.confidence,
            "explanation": self.explanation,
            "missing_evidence": list(self.missing_evidence),
            "valid_until": self.valid_until,
        }
        if self.fusion_run_id is not None:
            result["fusion_run_id"] = self.fusion_run_id
        if self.primary_class is not None:
            result["primary_class"] = self.primary_class
        if self.zone is not None:
            result["zone"] = self.zone
        if self.risk_score is not None:
            result["risk_score"] = self.risk_score
        if self.contradicting_event_ids is not None:
            result["contradicting_event_ids"] = list(self.contradicting_event_ids)
        if self.participating_sources is not None:
            result["participating_sources"] = list(self.participating_sources)
        if self.spatial_estimate is not None:
            result["spatial_estimate"] = dict(self.spatial_estimate)
        if self.evidence_hash is not None:
            result["evidence_hash"] = self.evidence_hash
        if self.created_at is not None:
            result["created_at"] = self.created_at
        if self.status is not None:
            result["status"] = self.status
        if self.extra_fields:
            for k, v in self.extra_fields.items():
                if k not in result:
                    result[k] = v
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DomainAlert:
        """Construct DomainAlert from a dictionary safely preserving upstream fields."""
        known_keys = {
            "alert_id",
            "supporting_event_ids",
            "risk_level",
            "confidence",
            "explanation",
            "missing_evidence",
            "valid_until",
            "fusion_run_id",
            "primary_class",
            "zone",
            "risk_score",
            "contradicting_event_ids",
            "participating_sources",
            "spatial_estimate",
            "evidence_hash",
            "created_at",
            "status",
        }
        extra = {k: v for k, v in data.items() if k not in known_keys}

        risk_score_raw = data.get("risk_score")
        risk_score_val = float(risk_score_raw) if risk_score_raw is not None else None

        contra_raw = data.get("contradicting_event_ids")
        contra_val = list(contra_raw) if contra_raw is not None else None

        sources_raw = data.get("participating_sources")
        sources_val = list(sources_raw) if sources_raw is not None else None

        spatial_raw = data.get("spatial_estimate")
        spatial_val = dict(spatial_raw) if isinstance(spatial_raw, dict) else None

        return cls(
            alert_id=str(data["alert_id"]),
            supporting_event_ids=list(data.get("supporting_event_ids", [])),
            risk_level=str(data["risk_level"]),
            confidence=float(data["confidence"]),
            explanation=str(data["explanation"]),
            missing_evidence=list(data.get("missing_evidence", [])),
            valid_until=str(data["valid_until"]),
            fusion_run_id=str(data["fusion_run_id"]) if data.get("fusion_run_id") is not None else None,
            primary_class=str(data["primary_class"]) if data.get("primary_class") is not None else None,
            zone=str(data["zone"]) if data.get("zone") is not None else None,
            risk_score=risk_score_val,
            contradicting_event_ids=contra_val,
            participating_sources=sources_val,
            spatial_estimate=spatial_val,
            evidence_hash=str(data["evidence_hash"]) if data.get("evidence_hash") is not None else None,
            created_at=str(data["created_at"]) if data.get("created_at") is not None else None,
            status=str(data["status"]) if data.get("status") is not None else None,
            extra_fields=extra,
        )


@dataclass(frozen=True)
class Recommendation:
    """Central AI recommendation proposal contract (strictly non-executable)."""
    recommendation_id: str
    alert_ids: list[str]
    proposed_task: str
    rationale: str
    evidence_hash: str
    policy_version: str
    status: str
    valid_until: str
    upstream_evidence_hashes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.proposed_task not in AllowedAction.values():
            raise ValueError(
                f"Invalid proposed_task '{self.proposed_task}'. "
                f"Must be one of: {sorted(AllowedAction.values())}"
            )
        if self.status not in RecommendationStatus.values():
            raise ValueError(
                f"Invalid status '{self.status}'. "
                f"Must be one of: {sorted(RecommendationStatus.values())}"
            )

    def to_dict(self) -> dict[str, Any]:
        base = asdict(self)
        if not self.upstream_evidence_hashes:
            base.pop("upstream_evidence_hashes", None)
        return base

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Recommendation:
        return cls(
            recommendation_id=str(data["recommendation_id"]),
            alert_ids=list(data.get("alert_ids", [])),
            proposed_task=str(data["proposed_task"]),
            rationale=str(data["rationale"]),
            evidence_hash=str(data["evidence_hash"]),
            policy_version=str(data["policy_version"]),
            status=str(data["status"]),
            valid_until=str(data["valid_until"]),
            upstream_evidence_hashes=list(data.get("upstream_evidence_hashes", [])),
        )


@dataclass(frozen=True)
class ApprovalDecision:
    """Module 5 human/operator decision contract."""
    decision_id: str
    recommendation_id: str
    evidence_hash: str
    operator_id: str
    role: str
    decision: str
    reason: str
    signed_at: str

    def __post_init__(self) -> None:
        if self.decision not in DecisionType.values():
            raise ValueError(
                f"Invalid decision '{self.decision}'. "
                f"Must be one of: {sorted(DecisionType.values())}"
            )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ApprovalDecision:
        return cls(
            decision_id=str(data["decision_id"]),
            recommendation_id=str(data["recommendation_id"]),
            evidence_hash=str(data["evidence_hash"]),
            operator_id=str(data["operator_id"]),
            role=str(data["role"]),
            decision=str(data["decision"]),
            reason=str(data["reason"]),
            signed_at=str(data["signed_at"]),
        )


@dataclass(frozen=True)
class DecisionStatus:
    """Module 4 final decision status emission contract."""
    event_id: str
    recommendation_id: str
    decision_id: str
    status: str
    reason: str
    committed_at: str
    audit_ref: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DecisionStatus:
        return cls(
            event_id=str(data["event_id"]),
            recommendation_id=str(data["recommendation_id"]),
            decision_id=str(data["decision_id"]),
            status=str(data["status"]),
            reason=str(data["reason"]),
            committed_at=str(data["committed_at"]),
            audit_ref=str(data["audit_ref"]),
        )


@dataclass(frozen=True)
class EventEnvelope:
    """Common event envelope wrapping all cross-module messages."""
    message_id: str
    message_type: str
    schema_version: str
    run_id: str
    producer: str
    produced_at: str
    correlation_id: str
    causation_id: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EventEnvelope:
        return cls(
            message_id=str(data["message_id"]),
            message_type=str(data["message_type"]),
            schema_version=str(data["schema_version"]),
            run_id=str(data["run_id"]),
            producer=str(data["producer"]),
            produced_at=str(data["produced_at"]),
            correlation_id=str(data["correlation_id"]),
            causation_id=str(data["causation_id"]),
            payload=dict(data.get("payload", {})),
        )


@dataclass(frozen=True)
class ServiceHealth:
    """Canonical ServiceHealth contract matching service_health.schema.json."""
    event_id: str
    service_id: str
    state: str
    version: str
    checked_at: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize ServiceHealth to dictionary matching JSON schema."""
        return {
            "event_id": self.event_id,
            "service_id": self.service_id,
            "state": self.state,
            "version": self.version,
            "checked_at": self.checked_at,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ServiceHealth:
        """Construct ServiceHealth from dictionary with validation."""
        required = ["event_id", "service_id", "state", "version", "checked_at"]
        for key in required:
            if key not in data:
                raise KeyError(f"Missing required ServiceHealth field: '{key}'")
        state_val = str(data["state"]).upper()
        if state_val not in ServiceHealthState.values():
            raise ValueError(
                f"Invalid ServiceHealth state '{data['state']}'. Must be one of: {sorted(ServiceHealthState.values())}"
            )
        return cls(
            event_id=str(data["event_id"]),
            service_id=str(data["service_id"]),
            state=state_val,
            version=str(data["version"]),
            checked_at=str(data["checked_at"]),
            details=dict(data.get("details", {})),
        )

    def to_envelope(self, run_id: Optional[str] = None) -> EventEnvelope:
        """Wrap ServiceHealth in a standard RFC 4122 EventEnvelope for NATS/bus publication."""
        import uuid
        now_iso = self.checked_at
        msg_id = str(uuid.uuid4())
        r_id = run_id or str(uuid.uuid4())
        return EventEnvelope(
            message_id=msg_id,
            message_type="ServiceHealth",
            schema_version="1.0.0",
            run_id=r_id,
            producer=self.service_id,
            produced_at=now_iso,
            correlation_id=self.event_id,
            causation_id=self.event_id,
            payload=self.to_dict(),
        )

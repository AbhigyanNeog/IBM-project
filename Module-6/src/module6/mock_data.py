"""Synthetic payload generators for Module 6 mock publishing.

Generates schema-valid payloads for all 9 frozen message types using permitted
tabletop objects (boxes, bags, bottles, chairs, laboratory equipment).
Contains no real personal data, face recognition, or surveillance data.
"""

from datetime import datetime, timezone
import hashlib
from typing import Any, Optional

from module6.registry import MessageType

# Permitted tabletop objects per project safety / data guidelines
TABLETOP_OBJECTS = ["box", "bag", "bottle", "chair", "laboratory_equipment", "microscope", "flask"]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_hash(data: str) -> str:
    return f"sha256:{hashlib.sha256(data.encode('utf-8')).hexdigest()}"


def generate_source_frame_payload(
    seq: int = 1,
    source_id: str = "sensor-01",
    run_id: str = "mock-run-001",
) -> dict[str, Any]:
    """Generate a schema-valid SourceFrame payload (Module 1)."""
    ts = _now_iso()
    return {
        "event_id": f"sf-evt-{seq:03d}",
        "source_id": source_id,
        "captured_at": ts,
        "received_at": ts,
        "frame_ref": f"storage://tabletop/runs/{run_id}/frame_{seq:06d}.raw",
        "sequence": seq,
        "checksum": _compute_hash(f"raw_frame_{run_id}_{seq}"),
        "authorization_status": "AUTHORIZED",
        "schema_version": "1.0.0",
    }


def generate_source_health_payload(
    seq: int = 1,
    source_id: str = "sensor-01",
    state: str = "HEALTHY",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid SourceHealth payload (Module 1)."""
    return {
        "event_id": f"sh-evt-{seq:03d}",
        "source_id": source_id,
        "state": state,
        "last_seen": _now_iso(),
        "frame_rate": 30.0,
        "time_offset_ms": 2.5,
        "drop_count": 0,
        "reason": "Nominal tabletop sensor capture",
    }


def generate_unit_event_payload(
    seq: int = 1,
    parent_frame_id: str = "sf-evt-001",
    detected_class: str = "bottle",
    confidence: float = 0.92,
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid UnitEvent payload (Module 2)."""
    cls_name = detected_class if detected_class in TABLETOP_OBJECTS else "box"
    return {
        "event_id": f"ue-evt-{seq:03d}",
        "parent_frame_id": parent_frame_id,
        "model_id": "tabletop-detector-v1",
        "model_hash": _compute_hash("tabletop-detector-weights-v1"),
        "class": cls_name,
        "track_id": f"track-{seq:03d}",
        "confidence": confidence,
        "region": {"x": 120, "y": 80, "width": 45, "height": 90},
        "observed_at": _now_iso(),
    }


def generate_domain_alert_payload(
    seq: int = 1,
    supporting_event_ids: Optional[list[str]] = None,
    risk_level: str = "MEDIUM",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid DomainAlert payload (Module 3)."""
    evts = supporting_event_ids or [f"ue-evt-{seq:03d}"]
    return {
        "alert_id": f"alert-{seq:03d}",
        "supporting_event_ids": evts,
        "risk_level": risk_level,
        "confidence": 0.88,
        "explanation": "Permitted tabletop container observed outside designated holding area.",
        "missing_evidence": ["tare_weight_scale_confirmation"],
        "valid_until": datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + 3600, timezone.utc).isoformat(),
    }


def generate_recommendation_payload(
    seq: int = 1,
    alert_ids: Optional[list[str]] = None,
    proposed_task: str = "RELOCATE_TABLETOP_OBJECT",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid Recommendation payload (Module 4)."""
    alerts = alert_ids or [f"alert-{seq:03d}"]
    return {
        "recommendation_id": f"rec-{seq:03d}",
        "alert_ids": alerts,
        "proposed_task": proposed_task,
        "rationale": "Transfer container to tabletop storage rack per laboratory guideline.",
        "evidence_hash": _compute_hash(f"alert_chain_{seq}"),
        "policy_version": "v1.0.0",
        "status": "PROPOSED",
        "valid_until": datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + 1800, timezone.utc).isoformat(),
    }


def generate_approval_decision_payload(
    seq: int = 1,
    recommendation_id: str = "rec-001",
    decision: str = "APPROVED",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid ApprovalDecision payload (Module 5)."""
    return {
        "decision_id": f"dec-{seq:03d}",
        "recommendation_id": recommendation_id,
        "evidence_hash": _compute_hash(f"evidence_checked_{seq}"),
        "operator_id": "operator-lab-01",
        "role": "LAB_SUPERVISOR",
        "decision": decision,
        "reason": "Authorized relocation of tabletop container.",
        "signed_at": _now_iso(),
    }


def generate_decision_status_payload(
    seq: int = 1,
    recommendation_id: str = "rec-001",
    decision_id: str = "dec-001",
    status: str = "COMMITTED",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid DecisionStatus payload (Module 4)."""
    return {
        "event_id": f"ds-evt-{seq:03d}",
        "recommendation_id": recommendation_id,
        "decision_id": decision_id,
        "status": status,
        "reason": "Dispatched relocation instruction to lab assistant.",
        "committed_at": _now_iso(),
        "audit_ref": f"audit://tabletop/runs/001/tx/tx-{seq:04d}",
    }


def generate_state_update_payload(
    seq: int = 1,
    entity_id: str = "track-001",
    operation: str = "UPSERT",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid StateUpdate payload (Module 5 projector)."""
    payload_dict = {
        "object": "bottle",
        "status": "RELOCATED",
        "grid_position": {"x": 12, "y": 45},
    }
    return {
        "stream_version": seq,
        "entity_type": "TabletopAsset",
        "entity_id": entity_id,
        "operation": operation,
        "changed_at": _now_iso(),
        "payload_hash": _compute_hash(str(payload_dict)),
        "payload": payload_dict,
    }


def generate_service_health_payload(
    seq: int = 1,
    service_id: str = "mock-service-01",
    state: str = "HEALTHY",
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-valid ServiceHealth payload (every module)."""
    return {
        "event_id": f"shl-evt-{seq:03d}",
        "service_id": service_id,
        "state": state,
        "version": "1.0.0",
        "checked_at": _now_iso(),
        "details": {
            "subsystem": "tabletop_mock",
            "uptime_seconds": 3600,
            "status": "NOMINAL",
        },
    }


PAYLOAD_GENERATORS = {
    MessageType.SOURCE_FRAME: generate_source_frame_payload,
    MessageType.SOURCE_HEALTH: generate_source_health_payload,
    MessageType.UNIT_EVENT: generate_unit_event_payload,
    MessageType.DOMAIN_ALERT: generate_domain_alert_payload,
    MessageType.RECOMMENDATION: generate_recommendation_payload,
    MessageType.APPROVAL_DECISION: generate_approval_decision_payload,
    MessageType.DECISION_STATUS: generate_decision_status_payload,
    MessageType.STATE_UPDATE: generate_state_update_payload,
    MessageType.SERVICE_HEALTH: generate_service_health_payload,
}


def generate_synthetic_payload(
    message_type: str | MessageType,
    seq: int = 1,
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate a schema-compliant synthetic payload for any of the 9 frozen message types."""
    msg_type = MessageType(message_type) if isinstance(message_type, str) else message_type
    generator = PAYLOAD_GENERATORS.get(msg_type)
    if not generator:
        raise KeyError(f"No generator found for message type: {message_type}")
    return generator(seq=seq, **kwargs)

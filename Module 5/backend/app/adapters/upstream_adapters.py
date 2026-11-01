"""Upstream Ingress Adapters for Modules 1, 2, 3, and 4.

Translates external message payloads, envelopes, and persisted records from
upstream modules into Module 5 internal canonical models and StateDeltas:
- Module 1: Trusted Ingestion (SourceRegistry, SourceHealth, SourceFrame)
- Module 2: Unit AI & Tracking (UnitEvent, Track, Observation)
- Module 3: Domain Fusion & Explainable Risk (DomainAlert)
- Module 4: Central AI & Human Approval (Recommendation)

Strict invariants enforced:
- Preserves all original IDs, timestamps, source module identity, and evidence hashes.
- Does not synthesize fake coordinates or operational entities.
- Validates records before returning canonical models.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..models.internal_state import (
    EntityRecord,
    EntityStatus,
    OperationalAlert,
    OperationalRecommendation,
    StateDelta,
    StateOperation,
)
from .base import BaseEventAdapter


def _now_iso() -> str:
    """Current UTC timestamp in canonical ISO 8601 ending in Z."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _compute_sha256(data: Any) -> str:
    """Computes deterministic SHA-256 hash for JSON serializable payload."""
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


# ---------------------------------------------------------------------------
# Module 1 Normalizers
# ---------------------------------------------------------------------------

def normalize_module1_source(
    source_dict: Dict[str, Any],
    latest_health: Optional[Dict[str, Any]] = None,
) -> EntityRecord:
    """Normalizes Module 1 registered source and health into an EntityRecord."""
    source_id = str(source_dict.get("source_id", "unknown-source"))
    enabled = bool(source_dict.get("enabled", True))

    status = EntityStatus.ACTIVE if enabled else EntityStatus.INACTIVE
    last_seen = source_dict.get("registration_timestamp") or "2026-09-25T00:00:00.000Z"
    health_evidence: List[str] = []

    if latest_health:
        health_state = str(latest_health.get("state", "active")).lower()
        if health_state in ("active", "healthy"):
            status = EntityStatus.ACTIVE
        elif health_state == "degraded":
            status = EntityStatus.DEGRADED
        elif health_state in ("stale", "failing"):
            status = EntityStatus.STALE
        elif health_state in ("inactive", "stopped", "disconnected"):
            status = EntityStatus.INACTIVE

        if latest_health.get("last_seen"):
            last_seen = str(latest_health["last_seen"])
        if latest_health.get("event_id"):
            health_evidence.append(f"event:{latest_health['event_id']}")

    attributes: Dict[str, Any] = {
        "source_module": "Module 1",
        "ingestion_channel": "registry.json",
        "source_type": source_dict.get("type", "sensor"),
        "owner": source_dict.get("owner", "module1"),
        "permitted_purpose": source_dict.get("permitted_purpose"),
        "expected_location": source_dict.get("expected_location"),
        "enabled": enabled,
        "retention": source_dict.get("retention"),
        "registration_timestamp": source_dict.get("registration_timestamp"),
    }
    if latest_health:
        attributes["latest_health"] = {
            "state": latest_health.get("state"),
            "frame_rate": latest_health.get("frame_rate"),
            "time_offset_ms": latest_health.get("time_offset_ms"),
            "drop_count": latest_health.get("drop_count", 0),
            "reason": latest_health.get("reason"),
            "health_event_id": latest_health.get("event_id"),
        }

    return EntityRecord(
        entity_id=f"sensor-{source_id}",
        entity_type="sensor",
        source_id=source_id,
        coordinates=None,  # Module 1 sources are logical sensors, no fake coordinates
        confidence=1.0,
        status=status,
        last_observed_at=last_seen,
        attributes=attributes,
        evidence_hashes=health_evidence,
    )


def normalize_module1_event(frame_dict: Dict[str, Any]) -> EntityRecord:
    """Normalizes Module 1 SourceFrame event into an EntityRecord."""
    event_id = str(frame_dict.get("event_id", uuid.uuid4()))
    source_id = str(frame_dict.get("source_id", "unknown-source"))
    auth_status = str(frame_dict.get("authorization_status", "authorized"))
    checksum = frame_dict.get("checksum")

    evidence = [checksum] if checksum else []
    status = EntityStatus.ACTIVE if auth_status == "authorized" else EntityStatus.DEGRADED

    observed_at = frame_dict.get("captured_at") or frame_dict.get("received_at") or "2026-09-25T00:00:00.000Z"

    attributes: Dict[str, Any] = {
        "source_module": "Module 1",
        "ingestion_channel": "events.jsonl",
        "event_id": event_id,
        "sequence": frame_dict.get("sequence"),
        "frame_ref": frame_dict.get("frame_ref"),
        "captured_at": frame_dict.get("captured_at"),
        "received_at": frame_dict.get("received_at"),
        "authorization_status": auth_status,
        "schema_version": frame_dict.get("schema_version", "v1"),
    }

    return EntityRecord(
        entity_id=f"frame-{source_id}-{frame_dict.get('sequence', event_id[:8])}",
        entity_type="frame",
        source_id=source_id,
        coordinates=None,
        confidence=1.0 if auth_status == "authorized" else 0.5,
        status=status,
        last_observed_at=observed_at,
        attributes=attributes,
        evidence_hashes=evidence,
    )


# ---------------------------------------------------------------------------
# Module 2 Normalizers
# ---------------------------------------------------------------------------

def normalize_module2_event(event_dict: Dict[str, Any]) -> EntityRecord:
    """Normalizes Module 2 UnitEvent into an EntityRecord."""
    event_id = str(event_dict.get("event_id", uuid.uuid4()))
    track_id = str(event_dict.get("track_id", event_id[:8]))
    entity_class = str(event_dict.get("class") or event_dict.get("class_name") or "target")
    source_id = event_dict.get("source_id")

    raw_conf = event_dict.get("confidence", 1.0)
    try:
        confidence = float(raw_conf)
        confidence = max(0.0, min(1.0, confidence))
    except (ValueError, TypeError):
        confidence = 1.0

    observed_at = str(event_dict.get("observed_at") or "2026-09-28T05:36:23.518Z")

    # Check for geographic or spatial coordinates
    coordinates: Optional[Dict[str, float]] = None
    region = event_dict.get("region")
    if isinstance(region, dict):
        spatial_coords = region.get("spatial_coordinates")
        if isinstance(spatial_coords, dict) and "lat" in spatial_coords and "lon" in spatial_coords:
            coordinates = {
                "lat": float(spatial_coords["lat"]),
                "lon": float(spatial_coords["lon"]),
                "alt": float(spatial_coords.get("alt", 0.0)),
            }
        elif "x" in region and "y" in region:
            coordinates = {
                "x": float(region["x"]),
                "y": float(region["y"]),
            }
    elif isinstance(event_dict.get("position"), dict):
        pos = event_dict["position"]
        if "lat" in pos and "lon" in pos:
            coordinates = {
                "lat": float(pos["lat"]),
                "lon": float(pos["lon"]),
                "alt": float(pos.get("alt", 0.0)),
            }
        elif "center_x" in pos and "center_y" in pos:
            coordinates = {
                "x": float(pos["center_x"]),
                "y": float(pos["center_y"]),
            }

    evidence: List[str] = []
    if event_dict.get("model_hash"):
        evidence.append(str(event_dict["model_hash"]))

    attributes: Dict[str, Any] = {
        "source_module": "Module 2",
        "event_id": event_id,
        "track_id": track_id,
        "parent_frame_id": event_dict.get("parent_frame_id"),
        "model_id": event_dict.get("model_id"),
        "region": region,
        "local_condition": event_dict.get("local_condition"),
        "direction": event_dict.get("direction"),
        "velocity": event_dict.get("velocity"),
        "track_history": event_dict.get("track_history"),
        "provenance": event_dict.get("provenance"),
    }

    return EntityRecord(
        entity_id=f"track-{track_id}",
        entity_type=entity_class,
        source_id=source_id,
        coordinates=coordinates,
        confidence=confidence,
        status=EntityStatus.ACTIVE,
        last_observed_at=observed_at,
        attributes=attributes,
        evidence_hashes=evidence,
    )


# ---------------------------------------------------------------------------
# Module 3 Normalizers
# ---------------------------------------------------------------------------

def normalize_module3_alert(alert_dict: Dict[str, Any]) -> OperationalAlert:
    """Normalizes Module 3 DomainAlert into an OperationalAlert."""
    alert_id = str(alert_dict["alert_id"])
    risk_level = str(alert_dict.get("risk_level", "MEDIUM")).upper()

    raw_conf = alert_dict.get("confidence", 0.8)
    try:
        confidence = float(raw_conf)
        confidence = max(0.0, min(1.0, confidence))
    except (ValueError, TypeError):
        confidence = 0.8

    explanation = str(alert_dict.get("explanation", "Domain risk alert generated by fusion engine."))
    supporting = [str(x) for x in alert_dict.get("supporting_event_ids", [])]
    missing = [str(x) for x in alert_dict.get("missing_evidence", [])]
    valid_until = str(alert_dict.get("valid_until") or _now_iso())
    created_at = str(alert_dict.get("created_at") or _now_iso())
    evidence_hash = alert_dict.get("evidence_hash")

    spatial_est = alert_dict.get("spatial_estimate")
    if isinstance(spatial_est, dict):
        spatial_estimate = dict(spatial_est)
    else:
        spatial_estimate = None

    attributes: Dict[str, Any] = {
        "source_module": "Module 3",
        "fusion_run_id": alert_dict.get("fusion_run_id"),
        "primary_class": alert_dict.get("primary_class"),
        "zone": alert_dict.get("zone"),
        "risk_score": alert_dict.get("risk_score"),
        "contradicting_event_ids": alert_dict.get("contradicting_event_ids", []),
        "participating_sources": alert_dict.get("participating_sources", []),
        "status": alert_dict.get("status", "ACTIVE"),
    }

    return OperationalAlert(
        alert_id=alert_id,
        risk_level=risk_level,
        confidence=confidence,
        explanation=explanation,
        supporting_entity_ids=supporting,
        missing_evidence=missing,
        valid_until=valid_until,
        created_at=created_at,
        evidence_hash=evidence_hash,
        spatial_estimate=spatial_estimate,
        attributes=attributes,
    )


def extract_entity_from_module3_alert(alert_dict: Dict[str, Any]) -> Optional[EntityRecord]:
    """Extracts an EntityRecord from Module 3 alert if valid spatial estimate is present."""
    spatial = alert_dict.get("spatial_estimate")
    if not isinstance(spatial, dict):
        return None

    alert_id = str(alert_dict["alert_id"])
    primary_class = str(alert_dict.get("primary_class") or "threat")
    observed_at = str(alert_dict.get("created_at") or _now_iso())

    coordinates: Optional[Dict[str, float]] = None
    if "lat" in spatial and "lon" in spatial and spatial["lat"] is not None and spatial["lon"] is not None:
        coordinates = {
            "lat": float(spatial["lat"]),
            "lon": float(spatial["lon"]),
            "alt": float(spatial.get("alt", spatial.get("z", 0.0))),
        }
    elif "x" in spatial and "y" in spatial:
        coordinates = {
            "x": float(spatial["x"]),
            "y": float(spatial["y"]),
        }

    if not coordinates:
        return None

    raw_conf = alert_dict.get("confidence", 0.9)
    try:
        conf = max(0.0, min(1.0, float(raw_conf)))
    except (ValueError, TypeError):
        conf = 0.9

    evidence: List[str] = []
    if alert_dict.get("evidence_hash"):
        evidence.append(str(alert_dict["evidence_hash"]))

    return EntityRecord(
        entity_id=f"threat-{alert_id}",
        entity_type=primary_class,
        source_id=f"module3-{alert_dict.get('zone', 'zone')}",
        coordinates=coordinates,
        confidence=conf,
        status=EntityStatus.ACTIVE,
        last_observed_at=observed_at,
        attributes={
            "source_module": "Module 3",
            "derived_from_alert": alert_id,
            "zone": alert_dict.get("zone"),
            "risk_level": alert_dict.get("risk_level"),
            "uncertainty_radius_m": spatial.get("uncertainty_radius_m", 0.5),
        },
        evidence_hashes=evidence,
    )


# ---------------------------------------------------------------------------
# Module 4 Normalizers
# ---------------------------------------------------------------------------

def normalize_module4_recommendation(rec_dict: Dict[str, Any]) -> OperationalRecommendation:
    """Normalizes Module 4 Recommendation into an OperationalRecommendation."""
    rec_id = str(rec_dict["recommendation_id"])
    alert_ids = [str(x) for x in rec_dict.get("alert_ids", [])]
    proposed_task = str(rec_dict.get("proposed_task", "inspect area"))
    rationale = str(rec_dict.get("rationale", "Proposed action pending human verification."))
    evidence_hash = str(rec_dict.get("evidence_hash", ""))
    policy_version = str(rec_dict.get("policy_version", "1.0.0"))
    status = str(rec_dict.get("status", "Pending Review"))
    valid_until = str(rec_dict.get("valid_until") or _now_iso())
    created_at = str(rec_dict.get("created_at") or _now_iso())

    attributes: Dict[str, Any] = {
        "source_module": "Module 4",
        "upstream_evidence_hashes": rec_dict.get("upstream_evidence_hashes", []),
        "gate_status": "LOCKED (Stage 1 Read-Only)",
    }

    return OperationalRecommendation(
        recommendation_id=rec_id,
        alert_ids=alert_ids,
        proposed_task=proposed_task,
        rationale=rationale,
        evidence_hash=evidence_hash,
        policy_version=policy_version,
        status=status,
        valid_until=valid_until,
        created_at=created_at,
        attributes=attributes,
    )


# ---------------------------------------------------------------------------
# Pluggable BaseEventAdapter Implementations
# ---------------------------------------------------------------------------

class SourceFrameAdapter(BaseEventAdapter):
    """Adapter translating Module 1 SourceFrame messages."""

    def supported_message_type(self) -> str:
        return "SourceFrame"

    def adapt(self, envelope: Dict[str, Any], current_version: int) -> Optional[StateDelta]:
        payload = envelope.get("payload", envelope)
        entity = normalize_module1_event(payload)
        return StateDelta(
            delta_id=str(uuid.uuid4()),
            from_version=current_version,
            to_version=current_version + 1,
            entity_type="entity",
            entity_id=entity.entity_id,
            operation=StateOperation.UPSERT,
            timestamp=_now_iso(),
            payload_hash=_compute_sha256(entity.model_dump()),
            payload=entity.model_dump(),
        )


class UnitEventAdapter(BaseEventAdapter):
    """Adapter translating Module 2 UnitEvent messages."""

    def supported_message_type(self) -> str:
        return "UnitEvent"

    def adapt(self, envelope: Dict[str, Any], current_version: int) -> Optional[StateDelta]:
        payload = envelope.get("payload", envelope)
        entity = normalize_module2_event(payload)
        return StateDelta(
            delta_id=str(uuid.uuid4()),
            from_version=current_version,
            to_version=current_version + 1,
            entity_type="entity",
            entity_id=entity.entity_id,
            operation=StateOperation.UPSERT,
            timestamp=_now_iso(),
            payload_hash=_compute_sha256(entity.model_dump()),
            payload=entity.model_dump(),
        )


class DomainAlertAdapter(BaseEventAdapter):
    """Adapter translating Module 3 DomainAlert messages."""

    def supported_message_type(self) -> str:
        return "DomainAlert"

    def adapt(self, envelope: Dict[str, Any], current_version: int) -> Optional[StateDelta]:
        payload = envelope.get("payload", envelope)
        alert = normalize_module3_alert(payload)
        return StateDelta(
            delta_id=str(uuid.uuid4()),
            from_version=current_version,
            to_version=current_version + 1,
            entity_type="alert",
            entity_id=alert.alert_id,
            operation=StateOperation.UPSERT,
            timestamp=_now_iso(),
            payload_hash=_compute_sha256(alert.model_dump()),
            payload=alert.model_dump(),
        )


class RecommendationAdapter(BaseEventAdapter):
    """Adapter translating Module 4 Recommendation messages."""

    def supported_message_type(self) -> str:
        return "Recommendation"

    def adapt(self, envelope: Dict[str, Any], current_version: int) -> Optional[StateDelta]:
        payload = envelope.get("payload", envelope)
        rec = normalize_module4_recommendation(payload)
        return StateDelta(
            delta_id=str(uuid.uuid4()),
            from_version=current_version,
            to_version=current_version + 1,
            entity_type="recommendation",
            entity_id=rec.recommendation_id,
            operation=StateOperation.UPSERT,
            timestamp=_now_iso(),
            payload_hash=_compute_sha256(rec.model_dump()),
            payload=rec.model_dump(),
        )

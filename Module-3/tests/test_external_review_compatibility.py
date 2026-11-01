"""
Tests verifying Review B integration points between Module 2 and Module 3.
"""

import pytest
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from src.models import (
    CommonEnvelope,
    HealthState,
    RiskLevel,
    SourceHealthPayload,
    UnitEventPayload,
    BoundingRegion,
)
from src.entity_matcher import EntityCluster
from src.risk_scorer import RiskScorer
from src.main import app


client = TestClient(app)


def test_source_health_lowercase_and_nullable_reason():
    """Review B.1: SourceHealth accepts lowercase states and nullable reason."""
    # Test lowercase active
    p1 = SourceHealthPayload(
        event_id="sh-001",
        source_id="cam-lab-01",
        state="active",  # type: ignore
        last_seen="2026-11-01T12:00:00.000Z",
        frame_rate=25.0,
        reason=None,
    )
    assert p1.state == HealthState.HEALTHY
    assert p1.reason == "Normal operation"

    # Test lowercase idle
    p2 = SourceHealthPayload(
        event_id="sh-002",
        source_id="cam-lab-02",
        state="idle",  # type: ignore
        last_seen="2026-11-01T12:00:00.000Z",
        frame_rate=0.0,
        reason=None,
    )
    assert p2.state == HealthState.HEALTHY

    # Test lowercase degraded & stale
    p3 = SourceHealthPayload(
        event_id="sh-003",
        source_id="cam-lab-03",
        state="degraded",  # type: ignore
        last_seen="2026-11-01T12:00:00.000Z",
        frame_rate=5.0,
        reason="high latency",
    )
    assert p3.state == HealthState.DEGRADED
    assert p3.reason == "high latency"

    p4 = SourceHealthPayload(
        event_id="sh-004",
        source_id="cam-lab-04",
        state="stale",  # type: ignore
        last_seen="2026-11-01T12:00:00.000Z",
        frame_rate=0.0,
        reason=None,
    )
    assert p4.state == HealthState.STALE


def test_unit_event_local_condition_preservation_and_risk_bonus():
    """Review B.2: local_condition is preserved and triggers elevated risk scoring."""
    ue = UnitEventPayload(
        event_id="ue-anom-01",
        source_id="cam-01",
        parent_frame_id="frame-01",
        model_id="yolov8n",
        model_hash="sha256:" + "d" * 64,
        **{"class": "person"},
        track_id="trk-person-01",
        confidence=0.95,
        region=BoundingRegion(x=0.2, y=0.2, width=0.3, height=0.5, zone="ZONE_SECURE_PERIMETER"),
        observed_at="2026-11-01T12:00:00.000Z",
        local_condition="restricted_zone_entry",
    )
    assert ue.local_condition == "restricted_zone_entry"
    assert ue.attributes["local_condition"] == "restricted_zone_entry"
    assert ue.attributes["restricted_access"] is True

    # Test in RiskScorer
    cluster = EntityCluster(ue)

    scorer = RiskScorer()
    now_dt = datetime.now(timezone.utc)
    risk_level, risk_score = scorer.calculate_risk(cluster, now_dt)

    # Base prior for person (0.10) + default zone weight (1.0) + restricted_access anomaly bonus (0.25)
    # Without anomaly: 0.10 * (1.0 / 1.5) = 0.0667 (LOW)
    # With anomaly: 0.0667 + 0.25 = 0.3167 (MEDIUM)
    assert risk_score >= 0.30
    assert risk_level == RiskLevel.MEDIUM


def test_rest_endpoints_unit_event_and_source_health():
    """Review B.3: REST endpoints ingest UnitEvent and SourceHealth correctly."""
    # Test POST /events/source-health
    health_envelope = {
        "message_id": "msg-health-01",
        "message_type": "SourceHealth",
        "schema_version": "1.0.0",
        "run_id": "run-test",
        "producer": "Module 1",
        "payload": {
            "event_id": "sh-rest-01",
            "source_id": "cam-test-rest",
            "state": "active",
            "last_seen": "2026-11-01T12:00:00.000Z",
            "frame_rate": 20.0,
            "reason": None,
        },
    }
    resp = client.post("/events/source-health", json=health_envelope)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)

    # Test POST /events/unit
    unit_envelope = {
        "message_id": "msg-unit-01",
        "message_type": "UnitEvent",
        "schema_version": "1.0.0",
        "run_id": "run-test",
        "producer": "Module 2",
        "payload": {
            "event_id": "ue-rest-01",
            "source_id": "cam-test-rest",
            "parent_frame_id": "frame-parent-01",
            "model_id": "yolov8n",
            "model_hash": "sha256:" + "0" * 64,
            "class": "box",
            "track_id": "trk-01",
            "confidence": 0.85,
            "region": {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2},
            "observed_at": "2026-11-01T12:00:00.000Z",
            "local_condition": "restricted_zone_entry",
        },
    }
    resp2 = client.post("/events/unit", json=unit_envelope)
    assert resp2.status_code == 200
    alert = resp2.json()
    assert alert["alert_id"] is not None
    assert alert["primary_class"] == "box"
    assert "supporting_event_ids" in alert

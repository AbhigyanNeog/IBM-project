import json
import os
import pytest
from src.models import CommonEnvelope, RiskLevel, AlertStatus
from src.service import DomainFusionService


def load_fixture(fixture_name: str) -> dict:
    path = os.path.join(os.path.dirname(__file__), "../fixtures", fixture_name)
    with open(path, "r") as f:
        return json.load(f)


def test_multi_camera_agreement_pipeline():
    service = DomainFusionService()
    published_messages = []

    def mock_publish(subject: str, data: dict):
        published_messages.append((subject, data))

    service.set_publisher(mock_publish)

    fixture = load_fixture("scenario_multi_camera_agreement.json")
    events = fixture["events"]

    # Ingest Camera 1 event
    env1 = CommonEnvelope(**events[0])
    alert1 = service.process_unit_event(env1)

    assert alert1 is not None
    assert alert1.primary_class == "backpack"
    assert alert1.zone == "RESTRICTED_ZONE_ALPHA"
    assert len(alert1.participating_sources) == 1
    assert "laptop-cam-1" in alert1.participating_sources

    # Ingest Camera 2 event (corroborating observation)
    env2 = CommonEnvelope(**events[1])
    alert2 = service.process_unit_event(env2)

    assert alert2 is not None
    assert len(alert2.participating_sources) == 2
    assert "phone-cam-1" in alert2.participating_sources
    assert len(alert2.supporting_event_ids) == 2

    # Multi-camera agreement should raise fused confidence
    assert alert2.confidence > alert1.confidence
    assert alert2.risk_level in [RiskLevel.HIGH, RiskLevel.CRITICAL]

    # Verify evidence hash format
    assert alert2.evidence_hash.startswith("sha256:")
    assert len(alert2.evidence_hash) == 71  # "sha256:" + 64 hex characters

    # Verify explainability output mentions both sources
    assert "laptop-cam-1" in alert2.explanation
    assert "phone-cam-1" in alert2.explanation
    assert "Multi-camera agreement" in alert2.explanation


def test_evidence_hash_determinism():
    from src.models import DomainAlertPayload

    sup_ids = ["e2", "e1"]
    con_ids = ["e3"]
    h1 = DomainAlertPayload.calculate_evidence_hash(sup_ids, con_ids, 0.85, 0.90)
    # Different order of supporting IDs should produce same hash due to internal sorting
    h2 = DomainAlertPayload.calculate_evidence_hash(["e1", "e2"], con_ids, 0.85, 0.90)
    assert h1 == h2

    # Altering confidence must change hash
    h3 = DomainAlertPayload.calculate_evidence_hash(sup_ids, con_ids, 0.85, 0.91)
    assert h1 != h3

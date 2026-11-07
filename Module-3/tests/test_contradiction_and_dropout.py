import json
import os
from datetime import datetime, timedelta, timezone
import pytest
from src.models import CommonEnvelope, AlertStatus, HealthState, SourceHealthPayload
from src.service import DomainFusionService


def load_fixture(fixture_name: str) -> dict:
    path = os.path.join(os.path.dirname(__file__), "../fixtures", fixture_name)
    with open(path, "r") as f:
        return json.load(f)


def test_contradiction_handling():
    service = DomainFusionService()
    fixture = load_fixture("scenario_contradiction.json")
    events = fixture["events"]

    # Ingest detection from Cam 1
    env1 = CommonEnvelope(**events[0])
    alert1 = service.process_unit_event(env1)
    assert alert1 is not None

    # Ingest contradicting clear event from Cam 2
    env2 = CommonEnvelope(**events[1])
    alert2 = service.process_unit_event(env2)

    assert alert2 is not None
    assert len(alert2.contradicting_event_ids) == 1
    assert "WARNING: Disagreement noted" in alert2.explanation
    # Confidence should be penalised due to contradiction
    assert alert2.confidence < alert1.confidence


def test_source_health_dropout_downgrade():
    service = DomainFusionService()
    fixture = load_fixture("scenario_source_dropout.json")

    # Ingest detection
    unit_env = CommonEnvelope(**fixture["unit_event"])
    alert = service.process_unit_event(unit_env)
    assert alert is not None
    assert alert.status == AlertStatus.ACTIVE
    initial_conf = alert.confidence

    # Ingest SourceHealth disconnect event
    health_env = CommonEnvelope(**fixture["health_event"])
    affected_alerts = service.process_source_health(health_env)

    assert len(affected_alerts) == 1
    downgraded_alert = affected_alerts[0]
    assert downgraded_alert.status == AlertStatus.DOWNGRADED
    assert downgraded_alert.confidence < initial_conf
    assert "DISCONNECTED" in downgraded_alert.explanation


def test_alert_expiry():
    service = DomainFusionService()
    fixture = load_fixture("scenario_multi_camera_agreement.json")
    env = CommonEnvelope(**fixture["events"][0])
    alert = service.process_unit_event(env)

    # Immediately, alert is active
    assert alert.alert_id in service.expiry_manager.active_alerts

    # Advance time past TTL (35 seconds in future)
    future_time = datetime.now(timezone.utc) + timedelta(seconds=service.expiry_manager.ttl_seconds + 10)
    expired_list = service.expiry_manager.prune_and_expire(current_time=future_time)

    assert len(expired_list) == 1
    assert expired_list[0].status == AlertStatus.EXPIRED
    assert alert.alert_id not in service.expiry_manager.active_alerts

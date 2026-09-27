import json
import pytest
from fastapi.testclient import TestClient
from src.main import app, service
from src.models import CommonEnvelope

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["state"] == "HEALTHY"
    assert data["service_id"] == "services/domain-fusion"
    assert data["version"] == "1.0.0"
    assert "details" in data


def test_ingest_unit_event_api():
    envelope_data = {
        "message_id": "d0000000-0000-4000-8000-000000000001",
        "message_type": "UnitEvent",
        "schema_version": "1.0.0",
        "run_id": "r0000000-0000-4000-8000-000000000001",
        "producer": "services/unit-ai",
        "produced_at": "2026-09-25T10:00:00Z",
        "correlation_id": "c0000000-0000-4000-8000-000000000001",
        "causation_id": "f0000000-0000-4000-8000-000000000001",
        "payload": {
            "event_id": "e0000000-0000-4000-8000-000000000001",
            "source_id": "cam-01",
            "parent_frame_id": "frame-100",
            "model_id": "yolov8-edge",
            "model_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "class": "backpack",
            "track_id": "track-01",
            "confidence": 0.89,
            "region": {
                "x": 10.0,
                "y": 20.0,
                "width": 50.0,
                "height": 50.0,
                "zone": "RESTRICTED_ZONE_ALPHA"
            },
            "observed_at": "2026-09-25T10:00:00Z",
            "attributes": {"unattended": True}
        }
    }

    response = client.post("/events/unit", json=envelope_data)
    assert response.status_code == 200
    alert = response.json()
    assert alert["primary_class"] == "backpack"
    assert alert["zone"] == "RESTRICTED_ZONE_ALPHA"
    assert alert["risk_level"] in ["HIGH", "CRITICAL"]

    # Retrieve all alerts
    resp_alerts = client.get("/alerts")
    assert resp_alerts.status_code == 200
    assert len(resp_alerts.json()) >= 1

    # Retrieve alert by ID
    alert_id = alert["alert_id"]
    resp_single = client.get(f"/alerts/{alert_id}")
    assert resp_single.status_code == 200
    assert resp_single.json()["alert_id"] == alert_id

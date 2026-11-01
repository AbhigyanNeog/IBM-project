"""Test FastAPI snapshot and health REST endpoints."""

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["service"] == "module5-shared-operational-picture"
    assert data["status"] == "HEALTHY"
    assert data["stream_version"] == 0
    assert data["integrations"]["nats_bus"] == "INACTIVE (Pending Contract Verification)"
    assert data["integrations"]["approval_publishing"] == "LOCKED (Pending Authorization Contract)"


def test_snapshot_endpoint() -> None:
    response = client.get("/api/v1/state/snapshot")
    assert response.status_code == 200
    data = response.json()
    assert data["stream_version"] == 0
    assert data["operational_mode"] == "offline"
    assert data["entities"] == {}
    assert data["alerts"] == {}
    assert data["recommendations"] == {}
    assert "state_hash" in data


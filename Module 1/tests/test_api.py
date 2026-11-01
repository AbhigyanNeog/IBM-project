import base64
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from module1.main import create_app


def make_image_payload() -> dict:
    array = np.zeros((120, 120, 3), dtype=np.uint8)
    array[:, :, 0] = 255
    ok, payload = cv2.imencode(".jpg", array)
    assert ok
    return {
        "source_id": "replay-lab-01",
        "sequence": 1,
        "captured_at": "2026-09-25T09:30:12.123456Z",
        "image_base64": base64.b64encode(payload.tobytes()).decode("ascii"),
        "filename": "capture.jpg",
    }


def test_health_and_source_registration(tmp_path):
    app = create_app(registry_path=tmp_path / "test_registry_api.json")
    client = TestClient(app)

    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["module"] == "module1"

    source_id = "cam-api-unique"
    source = {
        "source_id": source_id,
        "type": "camera",
        "owner": "module1",
        "permitted_purpose": "local test",
        "expected_location": "lab",
        "enabled": True,
        "retention": "test-only",
    }
    create_response = client.post("/sources", json=source)
    assert create_response.status_code == 200
    get_response = client.get(f"/sources/{source_id}")
    assert get_response.status_code == 200
    assert get_response.json()["source_id"] == source_id


def test_ingest_frame_accepts_valid_payload_and_rejects_disabled_source(tmp_path):
    app = create_app(registry_path=tmp_path / "test_registry_ingest.json")
    client = TestClient(app)

    payload = make_image_payload()
    payload["source_id"] = "replay-lab-01"
    accepted = client.post("/ingest/frame", json=payload)
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    client.post("/sources", json={
        "source_id": "disabled-source-unique",
        "type": "camera",
        "owner": "module1",
        "permitted_purpose": "local test",
        "expected_location": "lab",
        "enabled": False,
        "retention": "test-only",
    })
    disabled_payload = {**payload, "source_id": "disabled-source-unique", "sequence": 2}
    rejected = client.post("/ingest/frame", json=disabled_payload)
    assert rejected.status_code == 403


def test_replay_api_and_recent_events_api(tmp_path):
    app = create_app(registry_path=tmp_path / "test_registry_replay.json")
    client = TestClient(app)

    replay_dir = Path("data/replay") if Path("data/replay").exists() else Path("Module 1/data/replay")
    response = client.post("/replay/start", json={"source_id": "replay-lab-01", "replay_file": str(replay_dir), "replay_rate": 1})
    assert response.status_code == 200
    assert response.json()["status"] == "started"

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "accepted_frames" in metrics.json()

    recent = client.get("/events/recent")
    assert recent.status_code == 200
    assert "events" in recent.json()


def test_duplicate_and_out_of_order_sequences(tmp_path):
    app = create_app(registry_path=tmp_path / "test_registry_seq.json")
    client = TestClient(app)

    payload = make_image_payload()
    payload["source_id"] = "replay-lab-01"
    
    # Case A: Valid sequence 2
    payload["sequence"] = 2
    accepted = client.post("/ingest/frame", json=payload)
    assert accepted.status_code == 200

    # Case B: Duplicate sequence 2
    duplicate = client.post("/ingest/frame", json=payload)
    assert duplicate.status_code == 409

    # Case C: Out-of-order sequence 1
    payload["sequence"] = 1
    out_of_order = client.post("/ingest/frame", json=payload)
    assert out_of_order.status_code == 409


"""
Integration tests for FastAPI Service in Module 2.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient
from app import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service_id"] == "module2-unit-ai"
    assert "model" in data
    assert "database" in data
    assert data["model"]["device"] == "cpu"


def test_detect_image_endpoint(client):
    response = client.post(
        "/detect",
        data={
            "image_path": "data/tabletop_lab_scene.jpg",
            "source_id": "test-api-cam",
            "conf_threshold": 0.35,
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["source_id"] == "test-api-cam"
    assert data["events_emitted"] > 0
    assert len(data["unit_events"]) > 0
    # Verify UnitEvent structure
    first_event = data["unit_events"][0]
    assert "event_id" in first_event
    assert "parent_frame_id" in first_event
    assert "class" in first_event
    assert "track_id" in first_event
    assert "confidence" in first_event
    assert "region" in first_event


def test_process_video_endpoint(client, tmp_path):
    # Create self-contained synthetic video for testing
    import cv2
    import numpy as np
    vid_file = tmp_path / "test_mini.mp4"
    writer = cv2.VideoWriter(str(vid_file), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
    for i in range(5):
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        cv2.rectangle(frame, (50 + i * 2, 50), (100 + i * 2, 100), (0, 255, 0), -1)
        writer.write(frame)
    writer.release()

    response = client.post(
        "/process-video",
        data={
            "video_path": str(vid_file),
            "source_id": "test-api-vid",
            "conf_threshold": 0.35,
            "max_frames": 5,
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["processed_frames"] == 5
    assert data["throughput_fps"] > 0.0


def test_query_endpoints(client):
    # 1. Observations
    obs_resp = client.get("/observations?limit=10")
    assert obs_resp.status_code == 200
    obs_data = obs_resp.json()
    assert "observations" in obs_data
    assert isinstance(obs_data["observations"], list)

    # 2. Tracks
    tracks_resp = client.get("/tracks?limit=10")
    assert tracks_resp.status_code == 200
    tracks_data = tracks_resp.json()
    assert "tracks" in tracks_data
    assert isinstance(tracks_data["tracks"], list)

    # 3. Events
    events_resp = client.get("/events?limit=10")
    assert events_resp.status_code == 200
    events_data = events_resp.json()
    assert "events" in events_data
    assert isinstance(events_data["events"], list)


def test_detect_live_frame_endpoint(client):
    """Test real-time base64 frame inference with YOLOv8n & ByteTrack."""
    import base64
    import cv2
    import numpy as np

    img = np.zeros((128, 128, 3), dtype=np.uint8)
    img[:, :] = (100, 100, 100)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    b64 = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")

    resp = client.post(
        "/detect/frame",
        json={
            "source_id": "laptop-webcam-01",
            "image_base64": b64,
            "conf_threshold": 0.35,
        }
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["source_id"] == "laptop-webcam-01"
    assert "inference_latency_ms" in data
    assert "annotated_base64" in data
    assert "model_id" in data



"""Tests for Module 1 Live Multi-Camera Ingestion and Console APIs."""
import base64
from fastapi.testclient import TestClient
from module1.main import create_app


def _sample_valid_jpeg() -> str:
    """Generate a minimal valid 64x64 JPEG image encoded as base64."""
    import numpy as np
    import cv2
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    img[:, :] = (0, 255, 128)  # greenish frame
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def test_multicam_endpoints_and_serving(tmp_path):
    reg_file = tmp_path / "test_reg.json"
    met_file = tmp_path / "test_met.json"
    app = create_app(registry_path=reg_file, metrics_path=met_file)
    client = TestClient(app)

    # 1. Test console and mobile web app serving
    resp_console = client.get("/console")
    assert resp_console.status_code == 200
    assert "NEXORA MODULE 1" in resp_console.text

    resp_camera = client.get("/camera?source_id=phone-cam-01")
    assert resp_camera.status_code == 200
    assert "NEXORA Mobile Camera Client" in resp_camera.text

    # 2. Test system IP endpoint
    resp_ip = client.get("/api/system/ip")
    assert resp_ip.status_code == 200
    data_ip = resp_ip.json()
    assert "local_ip" in data_ip
    assert data_ip["service"] == "module1-ingestion"

    # 3. Test pre-registered default multi-camera sources
    resp_sources = client.get("/sources")
    assert resp_sources.status_code == 200
    source_ids = [s["source_id"] for s in resp_sources.json()]
    assert "laptop-webcam-01" in source_ids
    assert "phone-cam-01" in source_ids
    assert "phone-cam-02" in source_ids
    assert "replay-lab-01" in source_ids

    # 4. Ingest frame for phone-cam-01
    b64_frame = _sample_valid_jpeg()
    ingest_payload = {
        "source_id": "phone-cam-01",
        "image_base64": b64_frame,
        "filename": "phone_test.jpg",
        "captured_at": "2026-11-03T10:00:00.000000Z",
    }
    resp_ingest = client.post("/ingest/frame", json=ingest_payload)
    assert resp_ingest.status_code == 200
    res_data = resp_ingest.json()
    assert res_data["status"] == "accepted"
    assert res_data["event"]["source_id"] == "phone-cam-01"
    assert res_data["event"]["sequence"] == 1
    assert res_data["event"]["checksum"].startswith("sha256:")

    # 5. Verify stats endpoint reflects ingested frame
    resp_stats = client.get("/api/sources/stats")
    assert resp_stats.status_code == 200
    stats = resp_stats.json()
    assert "phone-cam-01" in stats
    assert stats["phone-cam-01"]["has_frame"] is True
    assert stats["phone-cam-01"]["is_active"] is True
    assert stats["phone-cam-01"]["last_sequence"] == 1

    # 6. Verify frame retrieval
    resp_frame = client.get("/frame/latest/phone-cam-01")
    assert resp_frame.status_code == 200
    assert resp_frame.headers["content-type"] == "image/jpeg"
    assert len(resp_frame.content) > 100

    # 7. Ingest frame for laptop-webcam-01
    resp_webcam = client.post("/ingest/frame", json={
        "source_id": "laptop-webcam-01",
        "image_base64": b64_frame,
        "sequence": 100,
        "captured_at": "2026-11-03T10:00:01.000000Z",
    })
    assert resp_webcam.status_code == 200
    assert resp_webcam.json()["event"]["sequence"] == 100

    # 8. Test source toggle
    resp_toggle = client.post("/sources/phone-cam-02/toggle")
    assert resp_toggle.status_code == 200
    assert resp_toggle.json()["enabled"] is False

    # 9. Test source deletion
    resp_del = client.delete("/sources/phone-cam-02")
    assert resp_del.status_code == 200
    assert resp_del.json()["status"] == "deleted"

    resp_sources_after = client.get("/sources")
    remaining_ids = [s["source_id"] for s in resp_sources_after.json()]
    assert "phone-cam-02" not in remaining_ids


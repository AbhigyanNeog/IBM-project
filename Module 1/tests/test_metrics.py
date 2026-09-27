from pathlib import Path

from fastapi.testclient import TestClient

from module1.main import create_app


def test_metrics_endpoint_returns_expected_keys(tmp_path):
    app = create_app(registry_path=tmp_path / "test_registry_metrics.json")
    client = TestClient(app)

    response = client.get("/metrics")
    assert response.status_code == 200
    payload = response.json()
    for key in [
        "accepted_frames",
        "rejected_frames",
        "effective_frame_rate",
        "dropped_frames",
        "frame_loss_percentage",
        "ingestion_delay_ms",
        "p50_ingestion_latency_ms",
        "p95_ingestion_latency_ms",
    ]:
        assert key in payload

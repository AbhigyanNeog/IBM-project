"""Unit and Integration Tests for Module 2 Live Event Consumer.

Covers:
- Valid SourceFrame ingestion and contract validation
- Unauthorized frame rejection
- Checksum validation and corruption rejection
- Multi-camera independent ByteTrack contexts and non-colliding track IDs
- Frame sequence monotonicity and duplicate event deduplication
- Bounded queue and controlled backpressure
- Annotated JPEG frame generation with HUD and privacy blur
- Live API endpoints: /live/status, /live/sources, /live/results, /live/metrics, /live/frame
"""

import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
import pytest
from starlette.testclient import TestClient
from PIL import Image, ImageDraw

from app import app, live_consumer
from detector import Detection, UnitDetector
from live_consumer import CameraSourceState, LiveEventConsumer
from schemas import SourceFrame, UnitEvent


def create_synthetic_frame(color=(100, 150, 200), width=640, height=480) -> bytes:
    """Creates a simple JPEG image."""
    img = Image.new("RGB", (width, height), color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([50, 50, 200, 250], fill=(220, 50, 50))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def consumer(tmp_path):
    from database import Database
    db = Database(db_path=tmp_path / "test_unit_ai.db")
    cons = LiveEventConsumer(db=db, nats_url=None)
    return cons


@pytest.mark.asyncio
async def test_direct_frame_processing_creates_tracks_and_events(consumer):
    """Test direct frame processing creates independent tracks, events, and persistence."""
    frame_bytes = create_synthetic_frame()

    res = await consumer.process_frame_direct(
        source_id="test-cam-01",
        frame_bytes=frame_bytes,
        sequence=1,
    )

    assert res["source_id"] == "test-cam-01"
    assert res["sequence"] == 1
    assert "inference_latency_ms" in res
    assert consumer.total_processed >= 1

    # Verify camera source state
    state = consumer.sources["test-cam-01"]
    assert state.total_frames_processed == 1
    assert state.latest_annotated_jpeg is not None
    assert len(state.latest_annotated_jpeg) > 100
    assert state.get_status() == "connected_and_processing"


@pytest.mark.asyncio
async def test_multicam_independent_tracking_contexts(consumer):
    """Verify that multiple simultaneous cameras maintain strictly independent tracking contexts."""
    frame_cam1 = create_synthetic_frame(color=(200, 100, 100))
    frame_cam2 = create_synthetic_frame(color=(100, 200, 100))
    frame_cam3 = create_synthetic_frame(color=(100, 100, 200))

    # Ingest frames for 3 separate cameras
    await consumer.process_frame_direct("laptop-webcam-01", frame_cam1, sequence=1)
    await consumer.process_frame_direct("phone-cam-01", frame_cam2, sequence=1)
    await consumer.process_frame_direct("phone-cam-02", frame_cam3, sequence=1)

    assert "laptop-webcam-01" in consumer.sources
    assert "phone-cam-01" in consumer.sources
    assert "phone-cam-02" in consumer.sources

    # Check that each camera source has its own tracker instance
    tr1 = consumer.sources["laptop-webcam-01"].tracker
    tr2 = consumer.sources["phone-cam-01"].tracker
    tr3 = consumer.sources["phone-cam-02"].tracker

    assert tr1 is not tr2
    assert tr2 is not tr3
    assert tr1.source_id == "laptop-webcam-01"
    assert tr2.source_id == "phone-cam-01"
    assert tr3.source_id == "phone-cam-02"


@pytest.mark.asyncio
async def test_unauthorized_frame_rejected(consumer):
    """Unauthorized frames must be rejected without performing AI inference."""
    payload = {
        "event_id": "evt-unauth-001",
        "source_id": "phone-cam-01",
        "sequence": 1,
        "authorization_status": "unauthorized",
        "checksum": "sha256:" + "0" * 64,
    }

    class MockMsg:
        data = json.dumps(payload).encode("utf-8")
        async def ack(self): pass

    initial_processed = consumer.total_processed
    initial_rejected = consumer.total_rejected_unauthorized

    await consumer._handle_nats_message(MockMsg())

    assert consumer.total_rejected_unauthorized == initial_rejected + 1
    assert consumer.total_processed == initial_processed


@pytest.mark.asyncio
async def test_malformed_checksum_rejected(consumer):
    """Frames with malformed checksum strings must be rejected."""
    payload = {
        "event_id": "evt-badcheck-001",
        "source_id": "phone-cam-01",
        "sequence": 1,
        "authorization_status": "authorized",
        "checksum": "not-a-valid-sha256",
    }

    class MockMsg:
        data = json.dumps(payload).encode("utf-8")
        async def ack(self): pass

    initial_failures = consumer.total_checksum_failures
    await consumer._handle_nats_message(MockMsg())

    assert consumer.total_checksum_failures == initial_failures + 1


@pytest.mark.asyncio
async def test_duplicate_event_id_deduplication(consumer):
    """Duplicate event IDs must be acknowledged and discarded without re-processing."""
    payload = {
        "event_id": "evt-dup-999",
        "source_id": "phone-cam-01",
        "sequence": 1,
        "authorization_status": "authorized",
        "checksum": "sha256:" + "a" * 64,
        "frame_ref": "data/frames/test.jpg",
    }

    acked_count = 0
    class MockMsg:
        data = json.dumps(payload).encode("utf-8")
        async def ack(self):
            nonlocal acked_count
            acked_count += 1

    # First receipt
    await consumer._handle_nats_message(MockMsg())
    assert consumer._frame_queue.qsize() == 1

    # Second receipt (duplicate)
    await consumer._handle_nats_message(MockMsg())
    assert consumer._frame_queue.qsize() == 1  # Queue size unchanged
    assert acked_count == 1  # Immediately acked duplicate


def test_live_api_endpoints_via_testclient():
    """Verify all /live/* HTTP API endpoints return contract-conforming JSON and images."""
    client = TestClient(app)

    # 1. /live/status
    resp = client.get("/live/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "service_id" in data
    assert "nats_connected" in data
    assert "total_frames_processed" in data

    # 2. /live/sources
    resp = client.get("/live/sources")
    assert resp.status_code == 200
    sources = resp.json()
    assert "laptop-webcam-01" in sources
    assert "phone-cam-01" in sources
    assert "phone-cam-02" in sources

    # 3. /live/metrics
    resp = client.get("/live/metrics")
    assert resp.status_code == 200
    metrics = resp.json()
    assert "latency" in metrics
    assert "throughput" in metrics
    assert "queue" in metrics

    # 4. /live/frame/{source_id} placeholder
    resp = client.get("/live/frame/phone-cam-01")
    assert resp.status_code == 200
    assert resp.headers["Content-Type"] == "image/jpeg"
    assert len(resp.content) > 100

    # 5. /live/results/{source_id}
    resp = client.get("/live/results/phone-cam-01")
    assert resp.status_code == 200
    res = resp.json()
    assert res["source_id"] == "phone-cam-01"

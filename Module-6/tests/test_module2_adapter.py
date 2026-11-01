"""Unit and integration tests for Module 2 Integration Adapter (module2_adapter.py).

Verifies:
1. SourceFrame reception and unpacking.
2. Invocation of real Module 2 AI processing pipeline (YOLOv8n UnitDetector, IOUTracker).
3. Valid UnitEvent generation conforming strictly to frozen v1 schemas.
4. Schema validation using authoritative validate_message engine.
5. NATS publication over JetStream.
6. Malformed and invalid input handling without crashing.
7. Duplicate frame suppression (in-memory and checkpointed).
8. Temporary NATS failures, error telemetry, and retry / NAK behavior.
9. Recovery, restart checkpointing, and graceful shutdown.
10. ServiceHealth reporting and HealthAggregator integration.
11. Preservation of frozen message contracts (IDs, lineage, correlation, causation).
12. Full end-to-end integration over live NATS JetStream bus.
"""

import os
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch
import asyncio
import uuid
import pytest

from module6.adapters.module2_adapter import (
    AdapterTelemetry,
    Module2Adapter,
    Module2AdapterConfig,
    sha256_of_file,
)
from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.health_aggregator import HealthAggregator
from module6.nats_bus import NatsBus
from module6.registry import MessageType, get_topic
from module6.validator import validate_message


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------

@pytest.fixture
def workspace_root() -> Path:
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and Path(env_root).exists():
        return Path(env_root)
    p = Path(__file__).resolve().parent.parent.parent
    if (p / "Module 2").exists():
        return p
    for candidate in [Path("E:/IBM project"), p / "IBM project"]:
        if candidate.exists() and (candidate / "Module 2").exists():
            return candidate
    return p


@pytest.fixture
def module2_dir(workspace_root: Path) -> Path:
    return workspace_root / "Module 2"


@pytest.fixture
def real_frame_path(module2_dir: Path) -> Path:
    return module2_dir / "data" / "frames" / "cam-tabletop-photo" / "000000.jpg"


@pytest.fixture
def sample_source_frame_envelope(real_frame_path: Path) -> dict[str, Any]:
    event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat()
    checksum = sha256_of_file(real_frame_path) if real_frame_path.exists() else "sha256:" + "0" * 64

    payload = {
        "event_id": event_id,
        "source_id": "cam-tabletop-photo",
        "captured_at": now_str,
        "received_at": now_str,
        "frame_ref": str(real_frame_path),
        "sequence": 0,
        "checksum": checksum,
        "authorization_status": "authorized",
        "schema_version": "v1",
    }

    return build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=payload,
        producer="Module 1",
        run_id="run-test-fixture",
        correlation_id=event_id,
        causation_id=event_id,
        validate=True,
    )


# -----------------------------------------------------------------------------
# 1. Real AI Processing Pipeline & UnitEvent Generation
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_process_source_frame_valid_inference_and_unit_event_generation(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that a valid SourceFrame triggers real YOLOv8 inference and produces schema-valid UnitEvents."""
    config = Module2AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        conf_threshold=0.35,
        run_id="run-test-inference",
    )
    adapter = Module2Adapter(config=config)

    # Process without NATS publish (direct pipeline invocation)
    produced_events = await adapter.process_source_frame(
        sample_source_frame_envelope,
        publish=False,
    )

    # Verify inferences were generated
    assert len(produced_events) > 0, "Real YOLOv8 detector should detect objects in tabletop scene"
    assert adapter.telemetry.processed_frames == 1

    # Verify each produced envelope conforms strictly to frozen contracts
    parent_frame_id = sample_source_frame_envelope["payload"]["event_id"]

    for env in produced_events:
        # Strict validation against CommonMessageEnvelope and UnitEvent schemas
        validate_message(env, raise_on_error=True)

        assert env["message_type"] == "UnitEvent"
        assert env["producer"] == "Module 2"
        assert env["causation_id"] == parent_frame_id
        assert env["correlation_id"] == parent_frame_id

        payload = env["payload"]
        assert payload["parent_frame_id"] == parent_frame_id
        assert payload["class"] in {"bottle", "bag", "chair", "box", "lab_equipment"}
        assert 0.0 <= payload["confidence"] <= 1.0

        # Verify normalized bounding box
        region = payload["region"]
        assert 0.0 <= region["x"] <= 1.0
        assert 0.0 <= region["y"] <= 1.0
        assert 0.0 <= region["width"] <= 1.0
        assert 0.0 <= region["height"] <= 1.0

        # Verify model metadata
        assert payload["model_id"].startswith("yolov8n:")
        assert payload["model_hash"].startswith("sha256:")
        assert len(payload["model_hash"]) == 71  # "sha256:" + 64 hex chars


# -----------------------------------------------------------------------------
# 2. Security Boundaries: Authorization Rejection
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_security_rejection_of_unauthorized_source_frame(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify that unauthorized frames are rejected by the security boundary without AI inference."""
    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config)

    envelope = dict(sample_source_frame_envelope)
    envelope["payload"] = dict(envelope["payload"])
    envelope["payload"]["authorization_status"] = "unauthorized"

    produced = await adapter.process_source_frame(envelope, publish=False)

    assert len(produced) == 0
    assert adapter.telemetry.rejected_unauthorized == 1
    assert adapter.telemetry.processed_frames == 0
    # Processed event ID should be recorded to avoid reprocessing
    assert envelope["payload"]["event_id"] in adapter._processed_event_ids


@pytest.mark.asyncio
async def test_security_rejection_of_revoked_source_frame(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify that revoked frames are rejected by the security boundary."""
    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config)

    envelope = dict(sample_source_frame_envelope)
    envelope["payload"] = dict(envelope["payload"])
    envelope["payload"]["authorization_status"] = "revoked"

    produced = await adapter.process_source_frame(envelope, publish=False)

    assert len(produced) == 0
    assert adapter.telemetry.rejected_unauthorized == 1


# -----------------------------------------------------------------------------
# 3. Checksum Integrity Verification
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_checksum_verification_failure_rejects_corrupted_frame(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify that checksum mismatch is detected and rejected when verify_checksums is enabled."""
    config = Module2AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        verify_checksums=True,
    )
    adapter = Module2Adapter(config=config)

    envelope = dict(sample_source_frame_envelope)
    envelope["payload"] = dict(envelope["payload"])
    envelope["payload"]["checksum"] = "sha256:" + "bad" * 21 + "b"  # Corrupt checksum

    produced = await adapter.process_source_frame(envelope, publish=False)

    assert len(produced) == 0
    assert adapter.telemetry.checksum_failures == 1
    assert adapter.telemetry.processed_frames == 0


# -----------------------------------------------------------------------------
# 4. Missing and Unresolvable Frame Handling
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_missing_frame_file_handled_gracefully(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify missing frame files do not crash the service and are logged to telemetry."""
    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config)

    envelope = dict(sample_source_frame_envelope)
    envelope["payload"] = dict(envelope["payload"])
    envelope["payload"]["frame_ref"] = "non_existent/frames/missing.jpg"

    produced = await adapter.process_source_frame(envelope, publish=False)

    assert len(produced) == 0
    assert adapter.telemetry.missing_frame_files == 1


# -----------------------------------------------------------------------------
# 5. Deduplication Gate & Checkpointing
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_source_frame_suppression(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify duplicate SourceFrames with identical event_id are suppressed."""
    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config)

    # First pass: processes successfully
    events1 = await adapter.process_source_frame(sample_source_frame_envelope, publish=False)
    assert len(events1) > 0
    assert adapter.telemetry.processed_frames == 1

    # Second pass: duplicate skipped
    events2 = await adapter.process_source_frame(sample_source_frame_envelope, publish=False)
    assert len(events2) == 0
    assert adapter.telemetry.duplicate_frames_skipped == 1
    assert adapter.telemetry.processed_frames == 1


@pytest.mark.asyncio
async def test_checkpoint_persistence_and_restart_recovery(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify that checkpoint saves state to disk and a new adapter instance resumes safely."""
    ckpt_file = tmp_path / "m2_ckpt.json"
    config1 = Module2AdapterConfig(checkpoint_path=ckpt_file)
    adapter1 = Module2Adapter(config=config1)

    # Process on adapter 1
    events1 = await adapter1.process_source_frame(sample_source_frame_envelope, publish=False)
    assert len(events1) > 0
    assert ckpt_file.exists()

    # Create adapter 2 reading the same checkpoint file
    config2 = Module2AdapterConfig(checkpoint_path=ckpt_file)
    adapter2 = Module2Adapter(config=config2)

    # Adapter 2 should recognise event_id from checkpoint and suppress duplicate
    events2 = await adapter2.process_source_frame(sample_source_frame_envelope, publish=False)
    assert len(events2) == 0
    assert adapter2.telemetry.duplicate_frames_skipped == 1


# -----------------------------------------------------------------------------
# 6. ROI Zone and Local Condition Engine
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_roi_zone_local_condition_evaluated_and_preserved(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify ROI restricted zone evaluation attaches local_condition to UnitEvent."""
    config = Module2AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        roi_zone="0.0,0.0,1.0,1.0",  # Whole screen restricted zone
    )
    adapter = Module2Adapter(config=config)

    produced = await adapter.process_source_frame(sample_source_frame_envelope, publish=False)
    assert len(produced) > 0

    # At least one detection inside the restricted area
    has_condition = any(
        env["payload"].get("local_condition") is not None
        for env in produced
    )
    assert has_condition, "Detections in full-screen ROI must trigger local_condition"

    for env in produced:
        validate_message(env, raise_on_error=True)


# -----------------------------------------------------------------------------
# 7. Malformed Input Handling
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_malformed_source_frame_handled_safely(tmp_path: Path):
    """Verify that malformed or incomplete records are handled without unhandled exceptions."""
    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config)

    # Missing event_id
    bad_msg = {"random_key": "random_value"}
    produced = await adapter.process_source_frame(bad_msg, publish=False)

    assert len(produced) == 0
    assert adapter.telemetry.malformed_messages == 1


# -----------------------------------------------------------------------------
# 8. NATS JetStream Publication and Manual Ack
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_nats_publication_with_mock_bus(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify that UnitEvents are validated and published to the NATS bus."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock(return_value=MagicMock(seq=1))

    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config, bus=mock_bus)

    produced = await adapter.process_source_frame(sample_source_frame_envelope, publish=True)
    assert len(produced) > 0
    assert mock_bus.publish.await_count == len(produced)
    assert adapter.telemetry.published_unit_events == len(produced)


@pytest.mark.asyncio
async def test_publish_failure_records_error_and_does_not_ack(
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Verify that NATS publish errors do NOT acknowledge the inbound SourceFrame message."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock(side_effect=ConnectionError("NATS temporary outage"))

    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config, bus=mock_bus)

    raw_msg = MagicMock()
    raw_msg.ack = AsyncMock()
    raw_msg.nak = AsyncMock()

    # Invoke message handler directly
    await adapter._message_handler(sample_source_frame_envelope, raw_msg)

    # Must NOT call ack
    raw_msg.ack.assert_not_awaited()
    # Must call nak to allow JetStream redelivery
    raw_msg.nak.assert_awaited_once()
    assert adapter.telemetry.publish_errors > 0
    assert adapter.telemetry.processing_errors > 0


@pytest.mark.asyncio
async def test_contract_validation_error_acks_poison_pill(tmp_path: Path):
    """Verify that contract validation errors (poison pills) are acknowledged to prevent blocking."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True

    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config, bus=mock_bus)

    raw_msg = MagicMock()
    raw_msg.ack = AsyncMock()
    raw_msg.nak = AsyncMock()

    # Mock process_source_frame to raise ContractValidationError
    with patch.object(
        adapter,
        "process_source_frame",
        side_effect=ContractValidationError("Corrupt contract", []),
    ):
        await adapter._message_handler({"bad": "payload"}, raw_msg)

    # Poison pill acknowledged
    raw_msg.ack.assert_awaited_once()
    raw_msg.nak.assert_not_awaited()
    assert adapter.telemetry.malformed_messages == 1


# -----------------------------------------------------------------------------
# 9. ServiceHealth Reporting and Health Aggregator Integration
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_service_health_publication_and_schema_validation(tmp_path: Path):
    """Verify that ServiceHealth messages validate strictly and match frozen schemas."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock(return_value=MagicMock(seq=1))

    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config, bus=mock_bus)

    health_env = await adapter.publish_health(state="healthy")

    validate_message(health_env, raise_on_error=True)
    assert health_env["message_type"] == "ServiceHealth"
    assert health_env["producer"] == "Module 2"

    payload = health_env["payload"]
    assert payload["service_id"] == "module2-unit-ai"
    assert payload["state"] == "healthy"
    assert "model_id" in payload["details"]
    assert "telemetry" in payload["details"]


@pytest.mark.asyncio
async def test_service_health_consumed_by_module6_health_aggregator(tmp_path: Path):
    """Verify that ServiceHealth messages from Module 2 adapter are accepted by HealthAggregator."""
    config = Module2AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module2Adapter(config=config)

    health_env = await adapter.publish_health(state="healthy")

    agg = HealthAggregator()
    accepted = agg.process_message(health_env)
    assert accepted is True, "HealthAggregator must accept validated ServiceHealth from Module 2"

    snapshot = agg.get_snapshot()
    assert "module2-unit-ai" in snapshot
    assert snapshot["module2-unit-ai"]["state"] == "healthy"


# -----------------------------------------------------------------------------
# 10. Lifecycle, Heartbeat & Graceful Shutdown
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_lifecycle_heartbeat_and_graceful_shutdown(tmp_path: Path):
    """Verify that heartbeat task runs and shutdown cleans up gracefully."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock(return_value=MagicMock(seq=1))
    mock_bus.close = AsyncMock()

    config = Module2AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        health_interval=0.05,
    )
    adapter = Module2Adapter(config=config, bus=mock_bus)

    adapter.start_heartbeat()
    assert adapter._heartbeat_task is not None
    await asyncio.sleep(0.12)  # Allow heartbeat loop to execute

    assert mock_bus.publish.await_count >= 1

    await adapter.close()
    assert adapter._is_running is False
    assert adapter._heartbeat_task.done()


# -----------------------------------------------------------------------------
# 11. Live NATS End-to-End Integration
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_live_nats_end_to_end_source_frame_to_unit_event(
    nats_bus: NatsBus,
    sample_source_frame_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test full live JetStream integration: publish SourceFrame -> consume -> AI -> publish UnitEvent."""
    received_unit_events: list[dict[str, Any]] = []

    async def on_unit_event(decoded: dict[str, Any], raw_msg: Any):
        received_unit_events.append(decoded)
        await raw_msg.ack()

    durable_sub = f"test_live_sub_{uuid.uuid4().hex[:6]}"
    await nats_bus.subscribe(
        subject="hev.v1.unit.event",
        callback=on_unit_event,
        durable=durable_sub,
    )

    # Initialize adapter with live bus
    config = Module2AdapterConfig(
        checkpoint_path=tmp_path / "live_ckpt.json",
        consumer_name=f"test_live_consumer_{uuid.uuid4().hex[:6]}",
        run_id="run-live-test",
    )
    adapter = Module2Adapter(config=config, bus=nats_bus)
    await adapter.start_consumer()

    # Publish real SourceFrame to NATS JetStream
    await nats_bus.publish(sample_source_frame_envelope, validate=True)

    # Wait for processing and publication
    for _ in range(50):
        if len(received_unit_events) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_unit_events) > 0, "Subscriber must receive UnitEvents over live NATS bus"

    # Validate received envelopes
    source_event_id = sample_source_frame_envelope["payload"]["event_id"]
    for ue_env in received_unit_events:
        validate_message(ue_env, raise_on_error=True)
        assert ue_env["message_type"] == "UnitEvent"
        assert ue_env["producer"] == "Module 2"
        assert ue_env["payload"]["parent_frame_id"] == source_event_id

    await adapter.close()

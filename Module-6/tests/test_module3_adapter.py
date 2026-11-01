"""Unit and integration tests for Module 3 Integration Adapter (module3_adapter.py).

Verifies:
1. UnitEvent reception and unpacking.
2. Invocation of real Module 3 Domain Fusion pipeline (EntityMatcher, FusionEngine, RiskScorer, ExplainabilityGenerator).
3. Valid DomainAlert generation conforming strictly to frozen v1 schemas.
4. Schema validation using authoritative validate_message engine.
5. Multi-source evidence fusion and agreement.
6. Filtering of low-confidence detections.
7. Deduplication of incoming UnitEvents and SourceHealth updates.
8. Checkpoint persistence and restart recovery.
9. Camera dropout / SourceHealth handling and dynamic alert downgrading.
10. ServiceHealth reporting and Module 6 HealthAggregator compatibility.
11. NATS JetStream publication and error resilience.
12. Live NATS end-to-end event-to-alert flow.
"""

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch
import uuid
import pytest

from module6.adapters.module3_adapter import (
    Module3Adapter,
    Module3AdapterConfig,
    Module3Telemetry,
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
    if (p / "Module-3").exists():
        return p
    for candidate in [Path("E:/IBM project"), p / "IBM project"]:
        if candidate.exists() and (candidate / "Module-3").exists():
            return candidate
    return p


@pytest.fixture
def module3_dir(workspace_root: Path) -> Path:
    return workspace_root / "Module-3"


@pytest.fixture
def sample_unit_event_envelope() -> dict[str, Any]:
    event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    payload = {
        "event_id": event_id,
        "parent_frame_id": f"frame-{uuid.uuid4().hex[:8]}",
        "source_id": "cam-tabletop-01",
        "model_id": "yolov8n-edge",
        "model_hash": "sha256:7f9e8a5b2c1d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f",
        "class": "backpack",
        "track_id": "track-cam1-001",
        "confidence": 0.88,
        "region": {
            "x": 120.0,
            "y": 180.0,
            "width": 80.0,
            "height": 110.0,
            "zone": "RESTRICTED_ZONE_ALPHA",
        },
        "observed_at": now_str,
    }

    return build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload=payload,
        producer="Module 2",
        run_id="run-test-fixture",
        correlation_id=event_id,
        causation_id=event_id,
        validate=True,
    )


@pytest.fixture
def sample_source_health_envelope() -> dict[str, Any]:
    event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    payload = {
        "event_id": event_id,
        "source_id": "cam-tabletop-01",
        "state": "DISCONNECTED",
        "last_seen": now_str,
        "frame_rate": 0.0,
        "time_offset_ms": 120.0,
        "drop_count": 42,
        "reason": "Camera network interface unreachable",
    }

    return build_envelope(
        message_type=MessageType.SOURCE_HEALTH,
        payload=payload,
        producer="Module 1",
        run_id="run-test-fixture",
        correlation_id=event_id,
        causation_id=event_id,
        validate=True,
    )


# -----------------------------------------------------------------------------
# 1. Real Domain Fusion Processing & Alert Generation
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_process_unit_event_valid_alert_generation(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that a valid high-confidence UnitEvent generates a contract-compliant DomainAlert."""
    config = Module3AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        run_id="run-test-alert",
    )
    adapter = Module3Adapter(config=config)

    # Process without publishing (direct pipeline invocation)
    produced_alerts = await adapter.process_unit_event(
        sample_unit_event_envelope,
        publish=False,
    )

    assert len(produced_alerts) == 1, "High confidence backpack in restricted zone should produce an alert"
    assert adapter.telemetry.processed_unit_events == 1

    alert_env = produced_alerts[0]

    # Validate against frozen JSON schemas
    is_valid, errors = validate_message(alert_env)
    assert is_valid, f"Generated DomainAlert failed schema validation: {errors}"

    # Verify Common Envelope fields
    assert alert_env["message_type"] == "DomainAlert"
    assert alert_env["schema_version"] == "1.0.0"
    assert alert_env["producer"] == "Module 3"
    assert alert_env["run_id"] == sample_unit_event_envelope["run_id"]
    assert alert_env["correlation_id"] == sample_unit_event_envelope["correlation_id"]
    assert alert_env["causation_id"] == sample_unit_event_envelope["message_id"]

    # Verify DomainAlertPayload fields
    payload = alert_env["payload"]
    assert "alert_id" in payload and len(payload["alert_id"]) > 0
    assert payload["risk_level"] in ("LOW", "MEDIUM", "HIGH", "CRITICAL")
    assert 0.0 <= payload["confidence"] <= 1.0
    assert len(payload["supporting_event_ids"]) >= 1
    assert sample_unit_event_envelope["payload"]["event_id"] in payload["supporting_event_ids"]
    assert "cam-tabletop-01" in payload["participating_sources"]
    assert len(payload["explanation"]) > 0
    assert "evidence_hash" in payload
    assert payload["valid_until"].endswith("Z") or "+" in payload["valid_until"]


@pytest.mark.asyncio
async def test_process_unit_event_low_confidence_filtered(tmp_path: Path):
    """Test that very low-confidence detections below threshold are filtered as noise."""
    config = Module3AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        min_confidence_to_alert=0.35,
    )
    adapter = Module3Adapter(config=config)

    event_id = str(uuid.uuid4())
    low_conf_envelope = build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload={
            "event_id": event_id,
            "parent_frame_id": "frame-001",
            "source_id": "cam-01",
            "model_id": "yolov8n",
            "model_hash": "sha256:abc",
            "class": "chair",
            "track_id": "trk-1",
            "confidence": 0.10,  # Below threshold
            "region": {"x": 10, "y": 10, "width": 20, "height": 20, "zone": "COMMON_CORRIDOR"},
            "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        producer="Module 2",
        run_id="run-low-conf",
        validate=True,
    )

    alerts = await adapter.process_unit_event(low_conf_envelope, publish=False)
    assert len(alerts) == 0, "Low-confidence noise should not produce domain alert"
    assert adapter.telemetry.filtered_low_confidence == 1
    assert adapter.telemetry.processed_unit_events == 1


# -----------------------------------------------------------------------------
# 2. Deduplication and Checkpoint Persistence
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_unit_event_suppression(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that redelivered UnitEvents with identical event_id are safely skipped."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    # First delivery
    first_res = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(first_res) == 1
    assert adapter.telemetry.duplicate_events_skipped == 0

    # Second delivery of identical event
    second_res = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(second_res) == 0
    assert adapter.telemetry.duplicate_events_skipped == 1


@pytest.mark.asyncio
async def test_checkpoint_persistence_and_restart_recovery(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that checkpoint file persists processed IDs and recovers on adapter restart."""
    ckpt_file = tmp_path / "m3_checkpoint.json"
    config = Module3AdapterConfig(checkpoint_path=ckpt_file)

    # 1. First adapter instance processes event
    adapter1 = Module3Adapter(config=config)
    await adapter1.process_unit_event(sample_unit_event_envelope, publish=False)
    assert ckpt_file.exists()

    # 2. Second adapter instance created pointing to same checkpoint
    adapter2 = Module3Adapter(config=config)
    event_id = sample_unit_event_envelope["payload"]["event_id"]
    assert event_id in adapter2._processed_event_ids

    # 3. Redelivery skipped by second instance
    res = await adapter2.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(res) == 0
    assert adapter2.telemetry.duplicate_events_skipped == 1


# -----------------------------------------------------------------------------
# 3. Input Normalization & Error Resilience
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_region_array_normalization(tmp_path: Path):
    """Test that region provided as array [x, y, w, h] is safely converted to BoundingRegion dict."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    envelope = build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload={
            "event_id": str(uuid.uuid4()),
            "parent_frame_id": "frame-002",
            "source_id": "cam-02",
            "model_id": "yolov8n",
            "model_hash": "sha256:abc",
            "class": "backpack",
            "track_id": "trk-2",
            "confidence": 0.85,
            "region": [50.0, 60.0, 70.0, 80.0],  # Coordinate array format
            "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        producer="Module 2",
        run_id="run-norm",
        validate=True,
    )

    alerts = await adapter.process_unit_event(envelope, publish=False)
    assert len(alerts) == 1
    assert alerts[0]["payload"]["spatial_estimate"]["x"] > 0


@pytest.mark.asyncio
async def test_malformed_unit_event_handled_safely(tmp_path: Path):
    """Test that incoming message missing event_id is safely handled without raising unhandled errors."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    malformed_msg = {
        "message_type": "UnitEvent",
        "payload": {
            # Missing event_id
            "class": "backpack",
            "confidence": 0.9,
        }
    }

    res = await adapter.process_unit_event(malformed_msg, publish=False)
    assert res == []
    assert adapter.telemetry.malformed_messages == 1


# -----------------------------------------------------------------------------
# 4. Multi-Source Fusion and Dynamic Degradation
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_multi_camera_agreement_and_fusion(tmp_path: Path):
    """Test that multiple cameras observing the same object fuse evidence and boost confidence."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # Camera North observation
    env1 = build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload={
            "event_id": str(uuid.uuid4()),
            "parent_frame_id": "f-north-1",
            "source_id": "cam-north",
            "model_id": "yolov8n",
            "model_hash": "sha256:111",
            "class": "backpack",
            "track_id": "trk-n1",
            "confidence": 0.70,
            "region": {"x": 100, "y": 100, "width": 50, "height": 50, "zone": "RESTRICTED_ZONE_ALPHA"},
            "observed_at": now_iso,
        },
        producer="Module 2",
        run_id="run-fusion",
        validate=True,
    )

    # Camera South observation (overlapping spatiotemporally)
    env2 = build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload={
            "event_id": str(uuid.uuid4()),
            "parent_frame_id": "f-south-1",
            "source_id": "cam-south",
            "model_id": "yolov8n",
            "model_hash": "sha256:222",
            "class": "backpack",
            "track_id": "trk-s1",
            "confidence": 0.75,
            "region": {"x": 105, "y": 102, "width": 48, "height": 52, "zone": "RESTRICTED_ZONE_ALPHA"},
            "observed_at": now_iso,
        },
        producer="Module 2",
        run_id="run-fusion",
        validate=True,
    )

    alerts1 = await adapter.process_unit_event(env1, publish=False)
    alerts2 = await adapter.process_unit_event(env2, publish=False)

    assert len(alerts2) == 1
    fused_alert = alerts2[0]["payload"]
    assert "cam-north" in fused_alert["participating_sources"]
    assert "cam-south" in fused_alert["participating_sources"]
    assert len(fused_alert["supporting_event_ids"]) >= 2


@pytest.mark.asyncio
async def test_source_health_update_and_alert_downgrade(
    sample_unit_event_envelope: dict[str, Any],
    sample_source_health_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that a SourceHealth degradation downgrades active alerts reliant on that camera."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    # 1. Establish an active alert from cam-tabletop-01
    initial_alerts = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(initial_alerts) == 1
    alert_id = initial_alerts[0]["payload"]["alert_id"]

    # 2. Deliver SourceHealth with DISCONNECTED status
    downgraded_envelopes = await adapter.process_source_health(sample_source_health_envelope, publish=False)
    assert len(downgraded_envelopes) >= 1

    # 3. Verify downgraded alert schema conformance
    dg_alert = downgraded_envelopes[0]
    is_valid, errors = validate_message(dg_alert)
    assert is_valid, f"Downgraded alert failed schema validation: {errors}"
    assert dg_alert["payload"]["status"] == "DOWNGRADED"
    assert dg_alert["payload"]["alert_id"] == alert_id


# -----------------------------------------------------------------------------
# 5. ServiceHealth and Health Aggregator Integration
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_service_health_publication_and_schema_validation(tmp_path: Path):
    """Test that publish_health produces a strictly compliant ServiceHealth message."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()

    config = Module3AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        service_id="services/domain-fusion",
        producer="Module 3",
        run_id="run-health-test",
    )
    adapter = Module3Adapter(config=config, bus=mock_bus)

    health_env = await adapter.publish_health(state="healthy")

    # Validate against frozen schemas
    is_valid, errors = validate_message(health_env)
    assert is_valid, f"ServiceHealth failed schema validation: {errors}"

    payload = health_env["payload"]
    assert payload["service_id"] == "services/domain-fusion"
    assert payload["state"] == "healthy"
    assert "active_alerts_count" in payload["details"]
    assert "telemetry" in payload["details"]
    assert mock_bus.publish.called


@pytest.mark.asyncio
async def test_service_health_consumed_by_module6_health_aggregator(tmp_path: Path):
    """Test that Module 6's HealthAggregator accepts and tracks Module 3's ServiceHealth."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    health_env = await adapter.publish_health(state="healthy")

    aggregator = HealthAggregator()
    accepted = aggregator.process_message(health_env)
    assert accepted is True, "HealthAggregator must accept validated ServiceHealth from Module 3"

    snapshot = aggregator.get_snapshot()
    assert "services/domain-fusion" in snapshot
    assert snapshot["services/domain-fusion"]["state"] == "healthy"


# -----------------------------------------------------------------------------
# 6. NATS Handler & Resilience Tests
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_nats_publication_with_mock_bus(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that process_unit_event with publish=True correctly invokes NatsBus.publish."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()

    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config, bus=mock_bus)

    produced = await adapter.process_unit_event(sample_unit_event_envelope, publish=True)
    assert len(produced) == 1
    assert mock_bus.publish.called
    assert adapter.telemetry.published_domain_alerts == 1


@pytest.mark.asyncio
async def test_publish_failure_records_error_and_does_not_ack(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that publication network errors are recorded in telemetry and NAK is issued."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock(side_effect=RuntimeError("NATS connection dropped"))

    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config, bus=mock_bus)

    raw_msg = MagicMock()
    raw_msg.ack = AsyncMock()
    raw_msg.nak = AsyncMock()

    await adapter._unit_event_handler(sample_unit_event_envelope, raw_msg)

    # Verify message was NOT acknowledged
    assert not raw_msg.ack.called
    assert raw_msg.nak.called
    assert adapter.telemetry.publish_errors == 1


@pytest.mark.asyncio
async def test_contract_validation_error_acks_poison_pill(tmp_path: Path):
    """Test that contract-violating poison pills are recorded and ACKed to prevent stream deadlock."""
    mock_bus = MagicMock(spec=NatsBus)
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config, bus=mock_bus)

    raw_msg = MagicMock()
    raw_msg.ack = AsyncMock()
    raw_msg.nak = AsyncMock()

    # Create invalid message that causes ContractValidationError during processing
    invalid_msg = {
        "message_id": "not-valid",
        "payload": {
            "event_id": str(uuid.uuid4()),
            "class": 12345,  # Invalid: must be string
        }
    }

    # Simulate ContractValidationError
    with patch.object(adapter, "process_unit_event", side_effect=ContractValidationError("Invalid class type", [])):
        await adapter._unit_event_handler(invalid_msg, raw_msg)

    assert raw_msg.ack.called
    assert adapter.telemetry.malformed_messages == 1


@pytest.mark.asyncio
async def test_lifecycle_heartbeat_and_graceful_shutdown(tmp_path: Path):
    """Test background task startup, cancellation, and clean adapter closure."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()
    mock_bus.close = AsyncMock()

    config = Module3AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        health_interval=0.1,
        expiry_prune_interval=0.1,
    )
    adapter = Module3Adapter(config=config, bus=mock_bus)

    adapter.start_background_tasks()
    await asyncio.sleep(0.25)

    assert adapter._heartbeat_task is not None
    assert not adapter._heartbeat_task.done()

    await adapter.close()
    assert adapter._heartbeat_task.done()
    assert adapter._expiry_task.done()
    assert not adapter._is_running


@pytest.mark.asyncio
async def test_evidence_hash_determinism_and_explainability(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that generated DomainAlert contains deterministic SHA256 evidence hash and explainability."""
    config = Module3AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module3Adapter(config=config)

    produced = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(produced) == 1

    alert = produced[0]["payload"]
    assert alert["evidence_hash"].startswith("sha256:")
    assert len(alert["evidence_hash"]) == 71  # "sha256:" (7) + 64 hex chars
    assert "explanation" in alert and len(alert["explanation"]) > 20
    assert "backpack" in alert["explanation"].lower()


# -----------------------------------------------------------------------------
# 7. Live NATS End-to-End Verification
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_live_nats_end_to_end_unit_event_to_domain_alert(
    nats_bus: NatsBus,
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test full live JetStream integration: publish UnitEvent -> consume -> DomainAlert."""
    received_alerts: list[dict[str, Any]] = []

    async def on_domain_alert(decoded: dict[str, Any], raw_msg: Any):
        received_alerts.append(decoded)
        await raw_msg.ack()

    durable_sub = f"test_live_m3_sub_{uuid.uuid4().hex[:6]}"
    await nats_bus.subscribe(
        subject="hev.v1.domain.alert",
        callback=on_domain_alert,
        durable=durable_sub,
    )

    # Initialize adapter with live bus
    config = Module3AdapterConfig(
        checkpoint_path=tmp_path / "live_ckpt.json",
        consumer_name_unit_event=f"test_live_m3_consumer_{uuid.uuid4().hex[:6]}",
        consumer_name_source_health=f"test_live_m3_sh_{uuid.uuid4().hex[:6]}",
        run_id="run-live-test",
    )
    adapter = Module3Adapter(config=config, bus=nats_bus)
    await adapter.start_consumer()

    # Publish UnitEvent to NATS JetStream
    test_env = dict(sample_unit_event_envelope)
    test_env["message_id"] = str(uuid.uuid4())
    test_env["payload"]["event_id"] = str(uuid.uuid4())

    await nats_bus.publish(test_env, validate=True, subject="hev.v1.unit.event")

    # Wait for processing and publication
    for _ in range(50):
        if len(received_alerts) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_alerts) > 0, "Subscriber must receive DomainAlert over live NATS bus"

    # Validate received envelopes
    for alert_env in received_alerts:
        validate_message(alert_env, raise_on_error=True)
        assert alert_env["message_type"] == "DomainAlert"
        assert alert_env["producer"] == "Module 3"
        assert alert_env["payload"]["supporting_event_ids"][0] == test_env["payload"]["event_id"]

    await adapter.close()

"""Unit and integration tests for Module 5 Integration Adapter (module5_adapter.py).

Verifies:
1. Reception and processing of UnitEvents into track states.
2. Reception and processing of DomainAlerts into threat states.
3. Reception and processing of SourceHealth into sensor states.
4. Monotonic stream version sequencing and canonical payload hashes.
5. Strict schema validation of StateUpdate and ApprovalDecision envelopes.
6. Deduplication and restart recovery via persistent JSON checkpoint.
7. Handling of missing Module 4 (zero invented recommendations or simulated decisions).
8. Explicit human operator approval decision signing and projection.
9. ServiceHealth telemetry reporting and HealthAggregator integration.
10. NATS JetStream publication, error handling, ACK/NAK behavior, and poison-pill handling.
11. Live NATS end-to-end event-to-projection pipeline flow.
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

from module6.adapters.module5_adapter import (
    Module5Adapter,
    Module5AdapterConfig,
    Module5Telemetry,
    SharedOperationalPicture,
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
    if (p / "Module 5").exists():
        return p
    for candidate in [Path("E:/IBM project"), p / "IBM project"]:
        if candidate.exists() and (candidate / "Module 5").exists():
            return candidate
    return p


@pytest.fixture
def sample_unit_event_envelope() -> dict[str, Any]:
    event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    payload = {
        "event_id": event_id,
        "parent_frame_id": f"frame-{uuid.uuid4().hex[:8]}",
        "source_id": "cam-tabletop-photo",
        "model_id": "yolov8n",
        "model_hash": "sha256:7f9e8a5b2c1d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f",
        "class": "bottle",
        "track_id": "trk-cam1-001",
        "confidence": 0.8949,
        "region": {"x": 0.34, "y": 0.45, "width": 0.12, "height": 0.28, "zone": "TABLETOP_ZONE"},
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
def sample_domain_alert_envelope() -> dict[str, Any]:
    alert_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    payload = {
        "alert_id": alert_id,
        "fusion_run_id": "run-test-fixture",
        "primary_class": "backpack",
        "zone": "RESTRICTED_ZONE_ALPHA",
        "risk_level": "CRITICAL",
        "risk_score": 0.95,
        "confidence": 0.88,
        "supporting_event_ids": [str(uuid.uuid4())],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-north-01"],
        "spatial_estimate": {"x": 1.2, "y": 3.4, "z": 0.0, "zone": "RESTRICTED_ZONE_ALPHA", "uncertainty_radius_m": 0.4},
        "explanation": "Detected unescorted backpack in restricted area.",
        "missing_evidence": ["Expected source cam-02 offline"],
        "evidence_hash": "sha256:1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
        "created_at": now_str,
        "valid_until": now_str,
        "status": "ACTIVE",
    }

    return build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=payload,
        producer="Module 3",
        run_id="run-test-fixture",
        correlation_id=alert_id,
        causation_id=alert_id,
        validate=True,
    )


@pytest.fixture
def sample_source_health_envelope() -> dict[str, Any]:
    event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    payload = {
        "event_id": event_id,
        "source_id": "cam-tabletop-photo",
        "state": "HEALTHY",
        "last_seen": now_str,
        "frame_rate": 30.0,
        "time_offset_ms": 12.0,
        "drop_count": 0,
        "reason": "Normal operation",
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
# 1. State Mutation and StateUpdate Contract Verification
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_process_unit_event_updates_sop_and_produces_valid_state_update(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that UnitEvent mutates SOP track store and generates schema-valid StateUpdate."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    updates = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(updates) == 1
    assert adapter.telemetry.processed_unit_events == 1

    su_env = updates[0]
    is_valid, errors = validate_message(su_env)
    assert is_valid, f"StateUpdate failed schema validation: {errors}"

    assert su_env["message_type"] == "StateUpdate"
    assert su_env["producer"] == "Module 5 projector"
    assert su_env["causation_id"] == sample_unit_event_envelope["message_id"]

    p = su_env["payload"]
    assert p["stream_version"] == 1
    assert p["entity_type"] == "Track"
    assert p["entity_id"] == "trk-cam1-001"
    assert p["operation"] == "UPSERT"
    assert p["payload_hash"].startswith("sha256:")
    assert p["payload"]["class"] == "bottle"

    # Verify SOP internal track state
    assert "trk-cam1-001" in adapter.sop.tracks
    track = adapter.sop.tracks["trk-cam1-001"]
    assert track.class_name == "bottle"
    assert track.observation_count == 1


@pytest.mark.asyncio
async def test_process_domain_alert_updates_sop_and_produces_valid_state_update(
    sample_domain_alert_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that DomainAlert mutates SOP alert store and generates schema-valid StateUpdate."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    updates = await adapter.process_domain_alert(sample_domain_alert_envelope, publish=False)
    assert len(updates) == 1
    assert adapter.telemetry.processed_domain_alerts == 1

    su_env = updates[0]
    is_valid, errors = validate_message(su_env)
    assert is_valid, f"StateUpdate failed schema validation: {errors}"

    p = su_env["payload"]
    assert p["entity_type"] == "Alert"
    assert p["entity_id"] == sample_domain_alert_envelope["payload"]["alert_id"]
    assert p["operation"] == "UPSERT"
    assert p["payload"]["risk_level"] == "CRITICAL"
    assert p["payload"]["primary_class"] == "backpack"

    # Verify SOP internal alert state
    alert_id = sample_domain_alert_envelope["payload"]["alert_id"]
    assert alert_id in adapter.sop.alerts
    assert adapter.sop.alerts[alert_id].risk_level == "CRITICAL"


@pytest.mark.asyncio
async def test_process_expired_domain_alert_deletes_from_sop(
    sample_domain_alert_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that an expired DomainAlert produces a DELETE operation StateUpdate."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    # First add as active
    await adapter.process_domain_alert(sample_domain_alert_envelope, publish=False)

    # Next update with EXPIRED status
    expired_envelope = dict(sample_domain_alert_envelope)
    expired_envelope["message_id"] = str(uuid.uuid4())
    expired_envelope["payload"] = dict(sample_domain_alert_envelope["payload"])
    expired_envelope["payload"]["status"] = "EXPIRED"

    updates = await adapter.process_domain_alert(expired_envelope, publish=False)
    assert len(updates) == 1

    su_env = updates[0]
    is_valid, errors = validate_message(su_env)
    assert is_valid, f"StateUpdate failed schema validation: {errors}"

    p = su_env["payload"]
    assert p["entity_type"] == "Alert"
    assert p["operation"] == "DELETE"


@pytest.mark.asyncio
async def test_process_source_health_updates_sop_and_produces_valid_state_update(
    sample_source_health_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that SourceHealth mutates SOP sensor store and generates schema-valid StateUpdate."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    updates = await adapter.process_source_health(sample_source_health_envelope, publish=False)
    assert len(updates) == 1
    assert adapter.telemetry.processed_source_health == 1

    su_env = updates[0]
    is_valid, errors = validate_message(su_env)
    assert is_valid, f"StateUpdate failed schema validation: {errors}"

    p = su_env["payload"]
    assert p["entity_type"] == "Sensor"
    assert p["entity_id"] == "cam-tabletop-photo"
    assert p["operation"] == "UPSERT"
    assert p["payload"]["state"] == "HEALTHY"

    assert "cam-tabletop-photo" in adapter.sop.sensors


@pytest.mark.asyncio
async def test_monotonic_stream_version_sequencing(
    sample_unit_event_envelope: dict[str, Any],
    sample_domain_alert_envelope: dict[str, Any],
    sample_source_health_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that multiple events increment stream_version sequentially without gaps."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    u1 = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    u2 = await adapter.process_domain_alert(sample_domain_alert_envelope, publish=False)
    u3 = await adapter.process_source_health(sample_source_health_envelope, publish=False)

    assert u1[0]["payload"]["stream_version"] == 1
    assert u2[0]["payload"]["stream_version"] == 2
    assert u3[0]["payload"]["stream_version"] == 3
    assert adapter.sop.stream_version == 3


# -----------------------------------------------------------------------------
# 2. Deduplication and Checkpoint Persistence
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_duplicate_event_suppression(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that redelivered events are safely suppressed to prevent duplicate mutations."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    res1 = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(res1) == 1

    res2 = await adapter.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(res2) == 0
    assert adapter.telemetry.duplicate_events_skipped == 1


@pytest.mark.asyncio
async def test_checkpoint_persistence_and_restart_recovery(
    sample_unit_event_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that stream_version and processed IDs are persisted and restored upon adapter restart."""
    ckpt = tmp_path / "m5_ckpt.json"
    config = Module5AdapterConfig(checkpoint_path=ckpt)

    adapter1 = Module5Adapter(config=config)
    await adapter1.process_unit_event(sample_unit_event_envelope, publish=False)
    assert adapter1.sop.stream_version == 1
    assert ckpt.exists()

    # Restart adapter with same checkpoint
    adapter2 = Module5Adapter(config=config)
    assert adapter2.sop.stream_version == 1
    event_id = sample_unit_event_envelope["payload"]["event_id"]
    assert event_id in adapter2._processed_event_ids

    # Event skipped
    res = await adapter2.process_unit_event(sample_unit_event_envelope, publish=False)
    assert len(res) == 0
    assert adapter2.telemetry.duplicate_events_skipped == 1


@pytest.mark.asyncio
async def test_malformed_messages_handled_gracefully(tmp_path: Path):
    """Test that missing mandatory IDs are caught without crashing the service."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    res1 = await adapter.process_unit_event({"payload": {"class": "bottle"}}, publish=False)
    assert res1 == []
    res2 = await adapter.process_domain_alert({"payload": {"status": "ACTIVE"}}, publish=False)
    assert res2 == []
    res3 = await adapter.process_source_health({"payload": {"state": "HEALTHY"}}, publish=False)
    assert res3 == []
    assert adapter.telemetry.malformed_messages == 3


# -----------------------------------------------------------------------------
# 3. Handling Missing Module 4 Isolation
# -----------------------------------------------------------------------------

def test_module4_absence_and_pending_status(tmp_path: Path):
    """Verify that Module 4 status is explicitly documented as pending and not simulated."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    snapshot = adapter.sop.get_snapshot()
    assert snapshot["module4_integration"] == "PENDING_MODULE_4_UNAVAILABLE"
    assert adapter.telemetry.published_approval_decisions == 0


@pytest.mark.asyncio
async def test_human_operator_approval_decision_explicit_recording(tmp_path: Path):
    """Test that explicit human operator decision commits produce strictly valid envelopes."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()

    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config, bus=mock_bus)

    rec_id = f"rec-{uuid.uuid4().hex[:8]}"
    ev_hash = "sha256:abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"

    dec_env, su_env = await adapter.record_operator_decision(
        recommendation_id=rec_id,
        evidence_hash=ev_hash,
        operator_id="operator-lead-42",
        role="COMMANDER",
        decision="APPROVED",
        reason="Visual confirmation on God's Eye View display.",
        publish=True,
    )

    # 1. Validate ApprovalDecision envelope
    is_valid_dec, errs_dec = validate_message(dec_env)
    assert is_valid_dec, f"ApprovalDecision validation failed: {errs_dec}"
    assert dec_env["message_type"] == "ApprovalDecision"
    assert dec_env["producer"] == "Module 5"
    assert dec_env["payload"]["decision"] == "APPROVED"
    assert dec_env["payload"]["operator_id"] == "operator-lead-42"

    # 2. Validate corresponding StateUpdate envelope
    is_valid_su, errs_su = validate_message(su_env)
    assert is_valid_su, f"StateUpdate validation failed: {errs_su}"
    assert su_env["message_type"] == "StateUpdate"
    assert su_env["producer"] == "Module 5 projector"
    assert su_env["payload"]["entity_type"] == "Decision"

    assert mock_bus.publish.call_count == 2
    assert adapter.telemetry.published_approval_decisions == 1
    assert adapter.telemetry.published_state_updates == 1


# -----------------------------------------------------------------------------
# 4. ServiceHealth and Health Aggregator
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_service_health_publication_and_schema_validation(tmp_path: Path):
    """Test that Module 5 emits schema-valid ServiceHealth reports."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()

    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config, bus=mock_bus)

    health_env = await adapter.publish_health(state="healthy")
    is_valid, errors = validate_message(health_env)
    assert is_valid, f"ServiceHealth validation failed: {errors}"

    assert health_env["message_type"] == "ServiceHealth"
    assert health_env["producer"] == "Module 5"
    p = health_env["payload"]
    assert p["service_id"] == "services/shared-operational-picture"
    assert p["state"] == "healthy"
    assert "active_tracks_count" in p["details"]
    assert "module4_status" in p["details"]
    assert p["details"]["module4_status"] == "PENDING_MODULE_4_UNAVAILABLE"


@pytest.mark.asyncio
async def test_service_health_consumed_by_health_aggregator(tmp_path: Path):
    """Test that Module 6's HealthAggregator accepts and tracks Module 5 ServiceHealth."""
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config)

    health_env = await adapter.publish_health(state="healthy")

    agg = HealthAggregator()
    accepted = agg.process_message(health_env)
    assert accepted is True, "HealthAggregator must accept Module 5 ServiceHealth"

    snapshot = agg.get_snapshot()
    assert "services/shared-operational-picture" in snapshot
    assert snapshot["services/shared-operational-picture"]["state"] == "healthy"


# -----------------------------------------------------------------------------
# 5. NATS Resilience, Error Handling, and Lifecycle
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_nats_publication_with_mock_bus(
    sample_domain_alert_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that process_domain_alert with publish=True invokes bus.publish."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()

    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config, bus=mock_bus)

    produced = await adapter.process_domain_alert(sample_domain_alert_envelope, publish=True)
    assert len(produced) == 1
    assert mock_bus.publish.called
    assert adapter.telemetry.published_state_updates == 1


@pytest.mark.asyncio
async def test_publish_failure_records_error_and_does_not_ack(
    sample_domain_alert_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test that transient publication network errors trigger NAK and record error."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock(side_effect=RuntimeError("NATS network outage"))

    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config, bus=mock_bus)

    raw_msg = MagicMock()
    raw_msg.ack = AsyncMock()
    raw_msg.nak = AsyncMock()

    await adapter._domain_alert_handler(sample_domain_alert_envelope, raw_msg)
    assert not raw_msg.ack.called
    assert raw_msg.nak.called
    assert adapter.telemetry.publish_errors == 1


@pytest.mark.asyncio
async def test_contract_validation_error_acks_poison_pill(tmp_path: Path):
    """Test that schema-invalid poison pills are ACKed to avoid blocking JetStream."""
    mock_bus = MagicMock(spec=NatsBus)
    config = Module5AdapterConfig(checkpoint_path=tmp_path / "ckpt.json")
    adapter = Module5Adapter(config=config, bus=mock_bus)

    raw_msg = MagicMock()
    raw_msg.ack = AsyncMock()
    raw_msg.nak = AsyncMock()

    with patch.object(adapter, "process_domain_alert", side_effect=ContractValidationError("Corrupt contract", [])):
        await adapter._domain_alert_handler({"bad": "payload"}, raw_msg)

    assert raw_msg.ack.called
    assert adapter.telemetry.malformed_messages == 1


@pytest.mark.asyncio
async def test_lifecycle_heartbeat_and_graceful_shutdown(tmp_path: Path):
    """Test background task startup, cancellation, and clean adapter closure."""
    mock_bus = MagicMock(spec=NatsBus)
    mock_bus.is_connected = True
    mock_bus.publish = AsyncMock()
    mock_bus.close = AsyncMock()

    config = Module5AdapterConfig(
        checkpoint_path=tmp_path / "ckpt.json",
        health_interval=0.1,
    )
    adapter = Module5Adapter(config=config, bus=mock_bus)
    adapter.start_background_tasks()
    await asyncio.sleep(0.2)

    assert adapter._heartbeat_task is not None
    assert not adapter._heartbeat_task.done()

    await adapter.close()
    assert adapter._heartbeat_task.done()
    assert not adapter._is_running


# -----------------------------------------------------------------------------
# 6. Live NATS End-to-End Integration
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_live_nats_end_to_end_domain_alert_to_state_update(
    nats_bus: NatsBus,
    sample_domain_alert_envelope: dict[str, Any],
    tmp_path: Path,
):
    """Test full live JetStream integration: publish DomainAlert -> SOP consumes -> publishes StateUpdate."""
    received_state_updates: list[dict[str, Any]] = []

    async def on_state_update(decoded: dict[str, Any], raw_msg: Any):
        received_state_updates.append(decoded)
        await raw_msg.ack()

    durable_sub = f"test_live_m5_sub_{uuid.uuid4().hex[:6]}"
    await nats_bus.subscribe(
        subject="hev.v1.state.update",
        callback=on_state_update,
        durable=durable_sub,
    )

    config = Module5AdapterConfig(
        checkpoint_path=tmp_path / "live_ckpt.json",
        consumer_name_ue=f"test_live_m5_ue_{uuid.uuid4().hex[:6]}",
        consumer_name_da=f"test_live_m5_da_{uuid.uuid4().hex[:6]}",
        consumer_name_sh=f"test_live_m5_sh_{uuid.uuid4().hex[:6]}",
        run_id="run-live-test",
    )
    adapter = Module5Adapter(config=config, bus=nats_bus)
    await adapter.start_consumer()

    # Publish DomainAlert to JetStream
    test_env = dict(sample_domain_alert_envelope)
    test_env["message_id"] = str(uuid.uuid4())
    test_env["payload"]["alert_id"] = str(uuid.uuid4())

    await nats_bus.publish(test_env, validate=True, subject="hev.v1.domain.alert")

    for _ in range(50):
        if len(received_state_updates) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_state_updates) > 0, "Subscriber must receive StateUpdate over live NATS bus"

    for su_env in received_state_updates:
        validate_message(su_env, raise_on_error=True)
        assert su_env["message_type"] == "StateUpdate"
        assert su_env["producer"] == "Module 5 projector"
        assert su_env["payload"]["entity_id"] == test_env["payload"]["alert_id"]

    await adapter.close()

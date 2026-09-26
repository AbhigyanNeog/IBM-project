"""Tests for Module 6 Service Health Reporter and Health Aggregator.

Covers:
- ServiceHealth contract validation and envelope generation.
- HealthReporter publishing over NATS JetStream.
- HealthAggregator in-memory state tracking.
- Independent multi-service health tracking.
- Out-of-order and duplicate report handling.
- Configurable stale service detection.
- Deterministic snapshot and descriptive summary reporting.
- Invalid message rejection.
- Real local NATS JetStream integration test.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from module6 import (
    ContractValidationError,
    HealthAggregator,
    HealthReporter,
    HealthState,
    MessageType,
    MockSubscriber,
    NatsBus,
    ServiceHealthRecord,
    build_envelope,
    get_topic,
    normalize_health_state,
    validate_message,
)


# ==============================================================================
# 1. HEALTH REPORTER TESTS (Requirement 11)
# ==============================================================================

def test_health_reporter_valid_message_generation():
    """1. Valid ServiceHealth message generation: constructs valid common envelope."""
    reporter = HealthReporter(bus=None, service_id="module-1", version="1.0.0")
    message = reporter.build_health_message(
        state=HealthState.HEALTHY,
        details={"sensor_connected": True, "fps": 30.0},
    )

    # Envelope validation
    assert message["message_type"] == "ServiceHealth"
    assert message["producer"] == "module-1"
    assert message["schema_version"] == "1.0.0"
    assert "message_id" in message
    assert "produced_at" in message

    # Payload validation
    payload = message["payload"]
    assert payload["service_id"] == "module-1"
    assert payload["state"] == "healthy"
    assert payload["version"] == "1.0.0"
    assert payload["details"] == {"sensor_connected": True, "fps": 30.0}
    assert "event_id" in payload
    assert "checked_at" in payload

    # Full contract schema validation
    is_valid, errors = validate_message(message)
    assert is_valid is True
    assert errors == []


def test_health_reporter_service_id_state_version_checked_at():
    """2-5. Verify correct service_id, state, version, and checked_at in payload."""
    custom_time = "2026-09-23T12:34:56.789012+00:00"
    reporter = HealthReporter(bus=None, service_id="module-2", version="2.5.1")
    message = reporter.build_health_message(
        service_id="module-2-subsystem",
        state="DEGRADED",
        version="3.0.0",
        checked_at=custom_time,
        event_id="custom-evt-99",
    )
    payload = message["payload"]
    assert payload["service_id"] == "module-2-subsystem"
    assert payload["state"] == "degraded"  # Normalized
    assert payload["version"] == "3.0.0"
    assert payload["checked_at"] == custom_time
    assert payload["event_id"] == "custom-evt-99"


def test_health_reporter_resolves_correct_frozen_subject():
    """6. Correct subject: resolves to 'hev.v1.service.health' via Topic Registry."""
    subject = get_topic(MessageType.SERVICE_HEALTH)
    assert subject == "hev.v1.service.health"


def test_health_reporter_rejects_invalid_health_data():
    """7-8. Invalid health data is rejected and fails validation."""
    # Empty service_id in constructor
    with pytest.raises(ValueError):
        HealthReporter(bus=None, service_id="")

    # Corrupt payload missing required fields
    corrupt_envelope = build_envelope(
        message_type=MessageType.SERVICE_HEALTH,
        payload={"service_id": "mod-1"},  # Missing event_id, state, version, checked_at, details
        producer="mod-1",
        run_id="run-bad",
        validate=False,
    )
    is_valid, errors = validate_message(corrupt_envelope, raise_on_error=False)
    assert is_valid is False
    assert len(errors) == 5

    # Should raise ContractValidationError when raise_on_error=True
    with pytest.raises(ContractValidationError):
        validate_message(corrupt_envelope, raise_on_error=True)


@pytest.mark.asyncio
async def test_health_reporter_publishes_via_nats_bus_to_subscriber(nats_bus: NatsBus):
    """9-10. Publisher uses NatsBus and message is received by real subscriber."""
    reporter = HealthReporter(bus=nats_bus, service_id="module-test-pub")
    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe(subject=get_topic(MessageType.SERVICE_HEALTH))

    # Publish report
    sent_msg, ack = await reporter.report(
        state=HealthState.HEALTHY,
        details={"status": "all_green"},
    )
    assert ack.seq > 0
    assert reporter.reported_count == 1

    # Receive report
    received = await subscriber.wait_for_count(1, timeout=3.0)
    assert len(received) == 1
    rx = received[0]
    assert rx["message_id"] == sent_msg["message_id"]
    assert rx["payload"]["service_id"] == "module-test-pub"
    assert rx["payload"]["state"] == "healthy"

    await subscriber.close()


# ==============================================================================
# 2. HEALTH AGGREGATOR TESTS (Requirement 12)
# ==============================================================================

def test_health_aggregator_receives_and_updates_service_state():
    """1-2. Aggregator processes ServiceHealth message and updates internal state."""
    aggregator = HealthAggregator()
    reporter = HealthReporter(bus=None, service_id="module-1")
    msg = reporter.build_health_message(state=HealthState.HEALTHY, details={"cpu": 12})

    updated = aggregator.process_message(msg)
    assert updated is True
    assert aggregator.received_count == 1
    assert aggregator.valid_count == 1

    snapshot = aggregator.get_snapshot()
    assert "module-1" in snapshot
    assert snapshot["module-1"]["state"] == "healthy"
    assert snapshot["module-1"]["details"] == {"cpu": 12}


def test_health_aggregator_tracks_multiple_services_independently():
    """3. Multiple services are tracked independently."""
    aggregator = HealthAggregator()
    rep1 = HealthReporter(bus=None, service_id="module-1")
    rep2 = HealthReporter(bus=None, service_id="module-2")
    rep3 = HealthReporter(bus=None, service_id="module-3")

    aggregator.process_message(rep1.build_health_message(state=HealthState.HEALTHY))
    aggregator.process_message(rep2.build_health_message(state=HealthState.DEGRADED))
    aggregator.process_message(rep3.build_health_message(state=HealthState.UNHEALTHY))

    snapshot = aggregator.get_snapshot()
    assert len(snapshot) == 3
    assert snapshot["module-1"]["state"] == "healthy"
    assert snapshot["module-2"]["state"] == "degraded"
    assert snapshot["module-3"]["state"] == "unhealthy"


def test_health_aggregator_retains_latest_health_report():
    """4. Latest health report is retained when newer timestamp arrives."""
    aggregator = HealthAggregator()
    reporter = HealthReporter(bus=None, service_id="module-1")

    # Time 1: Healthy
    now = datetime.now(timezone.utc)
    t1 = (now - timedelta(seconds=10)).isoformat()
    msg1 = reporter.build_health_message(state=HealthState.HEALTHY, checked_at=t1, version="1.0.0")
    aggregator.process_message(msg1)
    assert aggregator.get_snapshot()["module-1"]["state"] == "healthy"

    # Time 2: Degraded (newer timestamp)
    t2 = (now - timedelta(seconds=5)).isoformat()
    msg2 = reporter.build_health_message(state=HealthState.DEGRADED, checked_at=t2, version="1.0.1")
    aggregator.process_message(msg2)

    snapshot = aggregator.get_snapshot()
    assert snapshot["module-1"]["state"] == "degraded"
    assert snapshot["module-1"]["version"] == "1.0.1"
    assert snapshot["module-1"]["checked_at"] == t2


def test_health_aggregator_duplicate_messages_do_not_corrupt_state():
    """5. Duplicate messages do not corrupt state."""
    aggregator = HealthAggregator()
    reporter = HealthReporter(bus=None, service_id="module-1")
    msg = reporter.build_health_message(state=HealthState.HEALTHY)

    # Ingest same message twice
    res1 = aggregator.process_message(msg)
    res2 = aggregator.process_message(msg)

    assert res1 is True
    assert res2 is False  # Duplicate ignored
    assert aggregator.valid_count == 2
    snapshot = aggregator.get_snapshot()
    assert len(snapshot) == 1
    assert snapshot["module-1"]["state"] == "healthy"


def test_health_aggregator_out_of_order_reports_handled_correctly():
    """6. Out-of-order reports are handled correctly (older report ignored)."""
    aggregator = HealthAggregator()
    reporter = HealthReporter(bus=None, service_id="module-1")

    now = datetime.now(timezone.utc)
    # Newer report arrives first (checked_at: 5 seconds ago)
    newer_time = (now - timedelta(seconds=5)).isoformat()
    newer_msg = reporter.build_health_message(state=HealthState.HEALTHY, checked_at=newer_time)
    aggregator.process_message(newer_msg)

    # Older report arrives second (checked_at: 10 seconds ago)
    older_time = (now - timedelta(seconds=10)).isoformat()
    older_msg = reporter.build_health_message(state=HealthState.UNHEALTHY, checked_at=older_time)
    updated = aggregator.process_message(older_msg)

    assert updated is False  # Ignored because it is older
    snapshot = aggregator.get_snapshot()
    # State must still reflect the newer message (healthy), not the older (unhealthy)
    assert snapshot["module-1"]["state"] == "healthy"
    assert snapshot["module-1"]["checked_at"] == newer_time


def test_health_aggregator_stale_service_detection():
    """7. Stale services are detected without altering message envelope."""
    aggregator = HealthAggregator(health_timeout_seconds=30.0)
    reporter = HealthReporter(bus=None, service_id="module-1")

    # Checked 60 seconds ago
    now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=timezone.utc)
    old_time = (now - timedelta(seconds=60)).isoformat()

    msg = reporter.build_health_message(state=HealthState.HEALTHY, checked_at=old_time)
    aggregator.process_message(msg)

    # Evaluate snapshot at `now`
    snapshot = aggregator.get_snapshot(now=now)
    assert snapshot["module-1"]["is_stale"] is True
    assert snapshot["module-1"]["state"] == "stale"
    assert snapshot["module-1"]["reported_state"] == "healthy"
    assert snapshot["module-1"]["age_seconds"] == 60.0

    # Summary reflects 1 stale, 0 healthy
    summary = aggregator.get_summary(now=now)
    assert summary["stale"] == 1
    assert summary["healthy"] == 0
    assert summary["total_services"] == 1


def test_health_aggregator_snapshot_contains_expected_services_and_determinism():
    """8. Snapshot contains expected services and is deterministically ordered by service_id."""
    aggregator = HealthAggregator()
    # Insert in reverse order
    for name in ["module-5", "module-2", "module-1", "module-4"]:
        rep = HealthReporter(bus=None, service_id=name)
        aggregator.process_message(rep.build_health_message())

    snapshot = aggregator.get_snapshot()
    keys = list(snapshot.keys())
    assert keys == ["module-1", "module-2", "module-4", "module-5"]


def test_health_aggregator_summary_counts_are_correct():
    """9. Summary counts are accurate and purely descriptive."""
    aggregator = HealthAggregator(health_timeout_seconds=30.0)
    now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=timezone.utc)
    fresh_time = (now - timedelta(seconds=5)).isoformat()
    old_time = (now - timedelta(seconds=45)).isoformat()

    # 2 healthy (fresh)
    aggregator.process_message(HealthReporter(None, "mod-1").build_health_message(state="healthy", checked_at=fresh_time))
    aggregator.process_message(HealthReporter(None, "mod-2").build_health_message(state="healthy", checked_at=fresh_time))
    # 1 degraded (fresh)
    aggregator.process_message(HealthReporter(None, "mod-3").build_health_message(state="degraded", checked_at=fresh_time))
    # 1 unhealthy (fresh)
    aggregator.process_message(HealthReporter(None, "mod-4").build_health_message(state="unhealthy", checked_at=fresh_time))
    # 1 healthy but stale
    aggregator.process_message(HealthReporter(None, "mod-5").build_health_message(state="healthy", checked_at=old_time))

    summary = aggregator.get_summary(now=now)
    assert summary["healthy"] == 2
    assert summary["degraded"] == 1
    assert summary["unhealthy"] == 1
    assert summary["stale"] == 1
    assert summary["total_services"] == 5


def test_health_aggregator_invalid_messages_do_not_update_state():
    """10. Invalid ServiceHealth messages do not update state and log errors."""
    aggregator = HealthAggregator()

    # Corrupt message: missing payload required fields
    corrupt_msg = {
        "message_id": "00000000-0000-0000-0000-000000000000",
        "message_type": "ServiceHealth",
        "schema_version": "1.0.0",
        "producer": "module-bad",
        "produced_at": "2026-09-23T12:00:00Z",
        "run_id": "run-err",
        "correlation_id": "c-1",
        "causation_id": "c-2",
        "payload": {"invalid": "payload"},
    }

    updated = aggregator.process_message(corrupt_msg)
    assert updated is False
    assert aggregator.invalid_count == 1
    assert len(aggregator.errors) == 1
    assert len(aggregator.get_snapshot()) == 0


# ==============================================================================
# 3. REAL LOCAL NATS INTEGRATION TEST (Requirement 13)
# ==============================================================================

@pytest.mark.asyncio
async def test_real_nats_health_reporter_and_aggregator_integration(nats_bus: NatsBus):
    """13. Full integration test over local NATS JetStream:

    Health Reporters (Modules 1, 2, 3)
                 ↓
           NATS JetStream
                 ↓
          Health Aggregator
                 ↓
           Health Snapshot
    """
    # 1. Start Aggregator listening on NATS
    aggregator = HealthAggregator(bus=nats_bus, health_timeout_seconds=30.0)
    await aggregator.start()

    try:
        # 2. Set up reporters for three distinct modules
        rep1 = HealthReporter(bus=nats_bus, service_id="module-1", version="1.0.0")
        rep2 = HealthReporter(bus=nats_bus, service_id="module-2", version="1.2.0")
        rep3 = HealthReporter(bus=nats_bus, service_id="module-3", version="0.9.5")

        # 3. Publish reports
        await rep1.report(state="healthy", details={"subsystem": "data_ingestion", "status": "NOMINAL"})
        await rep2.report(state="healthy", details={"subsystem": "unit_ai", "status": "NOMINAL"})
        await rep3.report(state="degraded", details={"subsystem": "fusion", "warning": "high_latency"})

        # 4. Wait for aggregator to receive all 3 reports
        processed_count = await aggregator.wait_for_reports(count=3, timeout=4.0)
        assert processed_count == 3

        # 5. Verify Snapshot contents
        snapshot = aggregator.get_snapshot()
        assert len(snapshot) == 3
        assert "module-1" in snapshot
        assert "module-2" in snapshot
        assert "module-3" in snapshot

        assert snapshot["module-1"]["state"] == "healthy"
        assert snapshot["module-1"]["version"] == "1.0.0"
        assert snapshot["module-1"]["details"]["subsystem"] == "data_ingestion"

        assert snapshot["module-2"]["state"] == "healthy"
        assert snapshot["module-2"]["version"] == "1.2.0"

        assert snapshot["module-3"]["state"] == "degraded"
        assert snapshot["module-3"]["version"] == "0.9.5"
        assert snapshot["module-3"]["details"]["warning"] == "high_latency"

        # 6. Verify Summary counts
        summary = aggregator.get_summary()
        assert summary["healthy"] == 2
        assert summary["degraded"] == 1
        assert summary["unhealthy"] == 0
        assert summary["stale"] == 0
        assert summary["total_services"] == 3

    finally:
        await aggregator.stop()

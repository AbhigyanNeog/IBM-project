"""Live NATS JetStream integration tests for Module 6.

Validates end-to-end communication, JetStream stream configuration, contract validation,
and durable subscriber recovery on the local bus.
"""

import asyncio
import json
from pathlib import Path
import pytest

from module6 import (
    ContractValidationError,
    DEFAULT_STREAM_NAME,
    FROZEN_STREAM_SUBJECTS,
    MessageType,
    NatsBus,
    build_envelope,
    validate_message,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1"


def load_fixture(name: str) -> dict:
    with open(FIXTURES_DIR / "valid" / name, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.asyncio
async def test_nats_stream_creation_and_subject_coverage(nats_bus: NatsBus):
    """Verify that HEV_EVENTS stream exists and covers all 9 frozen v1 subjects."""
    stream_info = await nats_bus.js.stream_info(DEFAULT_STREAM_NAME)
    assert stream_info.config.name == DEFAULT_STREAM_NAME

    configured_subjects = stream_info.config.subjects
    assert len(configured_subjects) == 9
    for frozen_subject in FROZEN_STREAM_SUBJECTS:
        assert frozen_subject in configured_subjects


@pytest.mark.asyncio
async def test_publish_and_subscribe_valid_message(nats_bus: NatsBus):
    """Verify a valid SourceFrame message is published, received, and validated."""
    payload = load_fixture("source_frame_valid.json")
    message = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=payload,
        producer="module-1",
        run_id="run-int-001",
    )

    received_event = asyncio.Event()
    received_data = {}

    async def on_message(decoded: dict, raw_msg):
        received_data.update(decoded)
        await raw_msg.ack()
        received_event.set()

    # Subscribe to frozen subject hev.v1.source.frame
    sub = await nats_bus.subscribe(
        subject="hev.v1.source.frame",
        callback=on_message,
        validate_received=True,
    )

    # Publish message
    ack = await nats_bus.publish(message)
    assert ack.seq > 0

    # Wait for delivery
    await asyncio.wait_for(received_event.wait(), timeout=3.0)

    # Verify message fidelity
    assert received_data["message_id"] == message["message_id"]
    assert received_data["message_type"] == "SourceFrame"
    assert received_data["payload"]["frame_ref"] == payload["frame_ref"]

    # Verify received message validates against contract
    is_valid, errors = validate_message(received_data)
    assert is_valid is True
    assert errors == []

    await sub.unsubscribe()


@pytest.mark.asyncio
async def test_publish_rejects_contract_violations(nats_bus: NatsBus):
    """Verify publish operation blocks invalid messages and prevents delivery."""
    corrupt_payload = load_fixture("source_frame_valid.json")
    del corrupt_payload["checksum"]  # Remove required field

    # build_envelope with validate=False to create raw invalid message dict
    corrupt_message = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=corrupt_payload,
        producer="module-1",
        run_id="run-int-002",
        validate=False,
    )

    # Publishing with validation enabled must raise ContractValidationError
    with pytest.raises(ContractValidationError) as exc_info:
        await nats_bus.publish(corrupt_message, validate=True)

    assert "checksum" in str(exc_info.value)


@pytest.mark.asyncio
async def test_durable_subscriber_recovers_missed_messages(nats_server_process):
    """Verify a durable subscriber recovers messages published while disconnected.

    Flow:
    1. Subscriber connects with durable consumer identity.
    2. Receives and acks Message 1.
    3. Subscriber completely disconnects.
    4. Message 2 is published while subscriber is offline.
    5. Subscriber reconnects with identical durable identity.
    6. Message 2 is successfully recovered.
    """
    import uuid
    durable_consumer = f"durable-rec-{uuid.uuid4().hex[:8]}"
    subject = "hev.v1.unit.event"

    payload = load_fixture("unit_event_valid.json")
    msg1 = build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload=payload,
        producer="module-2",
        run_id="run-durable-01",
    )
    msg2 = build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload=payload,
        producer="module-2",
        run_id="run-durable-01",
    )

    # 1. Connect bus 1 and ensure stream
    bus1 = NatsBus(servers=nats_server_process)
    await bus1.connect()
    await bus1.ensure_stream(DEFAULT_STREAM_NAME, storage="memory")
    try:
        await bus1.js.purge_stream(DEFAULT_STREAM_NAME)
    except Exception:
        pass

    # 2. Publish msg1 and consume with durable pull consumer
    await bus1.publish(msg1)
    recovered_phase1 = await bus1.fetch_messages(
        subject=subject,
        durable=durable_consumer,
        batch=1,
    )
    assert len(recovered_phase1) == 1
    assert recovered_phase1[0]["message_id"] == msg1["message_id"]

    # 3. Disconnect bus1 (subscriber is now offline)
    await bus1.close()
    assert not bus1.is_connected

    # 4. Publisher connects independently and publishes msg2 to JetStream
    bus_publisher = NatsBus(servers=nats_server_process)
    await bus_publisher.connect()
    ack2 = await bus_publisher.publish(msg2)
    assert ack2.seq > 0
    await bus_publisher.close()

    # 5. Reconnect new subscriber using the SAME durable consumer identity
    bus_recovered = NatsBus(servers=nats_server_process)
    await bus_recovered.connect()

    # 6. Fetch previously missed messages
    recovered_phase2 = await bus_recovered.fetch_messages(
        subject=subject,
        durable=durable_consumer,
        batch=5,
    )

    assert len(recovered_phase2) == 1
    assert recovered_phase2[0]["message_id"] == msg2["message_id"]
    assert recovered_phase2[0]["payload"]["track_id"] == payload["track_id"]

    # Clean up
    await bus_recovered.close()


@pytest.mark.asyncio
async def test_nats_bus_clean_connect_and_close(nats_server_process):
    """Verify connect, context management, and clean shutdown."""
    bus = NatsBus(servers=nats_server_process)
    assert not bus.is_connected

    async with bus:
        assert bus.is_connected
        assert bus.nc.is_connected

    assert not bus.is_connected

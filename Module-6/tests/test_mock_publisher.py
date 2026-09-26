"""Tests for MockPublisher, MockSubscriber, and Synthetic Data Generators."""

import asyncio
import pytest

from module6 import (
    ContractValidationError,
    MessageType,
    MockPublisher,
    MockSubscriber,
    NatsBus,
    generate_synthetic_payload,
    get_producer,
    get_topic,
    list_message_types,
    validate_message,
    validate_payload,
)


# --- 1. Unit Tests (No Live Server Required) ---

@pytest.mark.parametrize("msg_type", list(MessageType))
def test_all_synthetic_payloads_pass_schema_validation(msg_type):
    """Verify that every mock generator produces a strictly schema-valid payload."""
    payload = generate_synthetic_payload(msg_type, seq=10)
    errors = validate_payload(msg_type, payload)
    assert errors == [], f"Generated payload for {msg_type} has schema errors: {errors}"


@pytest.mark.parametrize("msg_type", list(MessageType))
def test_mock_publisher_creates_valid_envelope_for_all_types(msg_type):
    """Verify MockPublisher.create_message produces valid envelopes for all 9 types."""
    publisher = MockPublisher(run_id="test-run-001")
    msg = publisher.create_message(msg_type, seq=1)

    is_valid, errors = validate_message(msg)
    assert is_valid is True, f"Validation failed for {msg_type}: {errors}"
    assert msg["message_type"] == msg_type.value
    assert msg["run_id"] == "test-run-001"
    assert msg["schema_version"] == "1.0.0"

    # Verify authorized producer assignment
    expected_producer = get_producer(msg_type)
    if msg_type != MessageType.SERVICE_HEALTH:
        assert msg["producer"] == expected_producer


def test_mock_publisher_rejects_unauthorized_producer():
    """Verify that attempting to create a message with an unauthorized producer fails."""
    publisher = MockPublisher()
    with pytest.raises(ValueError) as exc_info:
        # Module 1 produces SourceFrame, not Module 3
        publisher.create_message(
            message_type=MessageType.SOURCE_FRAME,
            producer="Module 3",
            allow_unauthorized_producer=False,
        )
    assert "Unauthorized producer 'Module 3'" in str(exc_info.value)


def test_mock_publisher_negative_test_helper():
    """Verify create_invalid_message creates messages that are rejected by the validator."""
    publisher = MockPublisher()

    # Missing field
    msg_missing = publisher.create_invalid_message(
        message_type=MessageType.SOURCE_FRAME,
        fault_type="missing_field",
        fault_field="checksum",
    )
    is_valid, errors = validate_message(msg_missing, raise_on_error=False)
    assert is_valid is False
    assert any("checksum" in e.field_path for e in errors)

    # Invalid confidence
    msg_conf = publisher.create_invalid_message(
        message_type=MessageType.UNIT_EVENT,
        fault_type="invalid_confidence",
        invalid_value=2.5,
    )
    is_valid, errors = validate_message(msg_conf, raise_on_error=False)
    assert is_valid is False
    assert any("confidence" in e.field_path for e in errors)

    # Unsupported version
    msg_ver = publisher.create_invalid_message(
        message_type=MessageType.DOMAIN_ALERT,
        fault_type="unsupported_version",
    )
    is_valid, errors = validate_message(msg_ver, raise_on_error=False)
    assert is_valid is False
    assert any("schema_version" in e.field_path for e in errors)


def test_mock_subscriber_in_memory_storage_and_filtering():
    """Verify MockSubscriber accurately stores and filters messages by type."""
    # Dummy bus without connection to test storage logic
    dummy_bus = NatsBus(servers="nats://127.0.0.1:4222")
    sub = MockSubscriber(dummy_bus)

    publisher = MockPublisher()
    msg1 = publisher.create_message(MessageType.SOURCE_FRAME, seq=1)
    msg2 = publisher.create_message(MessageType.UNIT_EVENT, seq=2)
    msg3 = publisher.create_message(MessageType.SOURCE_FRAME, seq=3)

    # Simulate message arrival
    sub._received_messages.extend([msg1, msg2, msg3])
    sub._received_message_ids.extend([m["message_id"] for m in [msg1, msg2, msg3]])
    sub._received_subjects.update(["hev.v1.source.frame", "hev.v1.unit.event"])

    assert sub.received_count == 3
    assert len(sub.received_message_ids) == 3

    frames = sub.get_messages_by_type("SourceFrame")
    assert len(frames) == 2
    assert frames[0]["message_id"] == msg1["message_id"]
    assert frames[1]["message_id"] == msg3["message_id"]

    events = sub.get_messages_by_type(MessageType.UNIT_EVENT)
    assert len(events) == 1
    assert events[0]["message_id"] == msg2["message_id"]

    sub.clear()
    assert sub.received_count == 0
    assert len(sub.received_messages) == 0


# --- 2. Live NATS Integration Tests ---

@pytest.mark.asyncio
async def test_mock_publisher_publish_and_subscriber_receive(nats_bus: NatsBus):
    """Verify MockPublisher publishes a message and MockSubscriber receives and verifies it."""
    publisher = MockPublisher(bus=nats_bus, run_id="run-mock-test")
    subscriber = MockSubscriber(bus=nats_bus)

    target_subject = get_topic(MessageType.DOMAIN_ALERT)
    await subscriber.subscribe(subject=target_subject, validate_received=True)

    # Publish synthetic DomainAlert
    sent_msg, ack = await publisher.publish(MessageType.DOMAIN_ALERT, seq=1)
    assert ack.seq > 0
    assert publisher.published_count == 1
    assert target_subject in publisher.published_subjects

    # Wait for subscriber receipt
    received_msgs = await subscriber.wait_for_messages(count=1, timeout=3.0)
    assert len(received_msgs) == 1
    rx_msg = received_msgs[0]

    # Verify ID, subject, and payload preservation
    assert rx_msg["message_id"] == sent_msg["message_id"]
    assert rx_msg["producer"] == "Module 3"
    assert rx_msg["payload"]["explanation"] == sent_msg["payload"]["explanation"]
    assert target_subject in subscriber.received_subjects

    await subscriber.unsubscribe()


@pytest.mark.asyncio
async def test_mock_publisher_publish_all_nine_types(nats_bus: NatsBus):
    """Verify publish_all_types publishes one valid message of each frozen type."""
    publisher = MockPublisher(bus=nats_bus, run_id="run-all-mock")
    subscribers = []

    # Subscribe to all 9 frozen subjects
    received_tracker = []

    async def collect(decoded, raw_msg):
        received_tracker.append(decoded)
        await raw_msg.ack()

    for msg_type in list(MessageType):
        subj = get_topic(msg_type)
        sub = await nats_bus.subscribe(subject=subj, callback=collect, validate_received=True)
        subscribers.append(sub)

    # Publish all 9 message types
    results = await publisher.publish_all_types(run_id="run-all-mock")
    assert len(results) == 9
    assert publisher.published_count == 9

    # Wait for all 9 messages of this run to arrive
    for _ in range(50):
        run_messages = [m for m in received_tracker if m.get("run_id") == "run-all-mock"]
        if len(run_messages) == 9:
            break
        await asyncio.sleep(0.05)

    run_messages = [m for m in received_tracker if m.get("run_id") == "run-all-mock"]
    assert len(run_messages) == 9
    received_types = {m["message_type"] for m in run_messages}
    assert len(received_types) == 9
    assert received_types == {t.value for t in MessageType}

    # Clean up
    for sub in subscribers:
        await sub.unsubscribe()

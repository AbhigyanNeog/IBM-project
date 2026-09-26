"""Focused test suite for Module 6 JSONL Capture and Replay System.

Satisfies all requirement 19 specifications:
1. Capture valid messages
2. Capture multiple messages
3. Capture preserves order
4. Capture preserves message IDs
5. Capture writes valid JSONL
6. Replay reads valid JSONL
7. Replay preserves order
8. Replay preserves message IDs
9. Replay preserves payloads
10. Dry-run performs no publish
11. Invalid JSONL is rejected
12. Invalid message is rejected
13. Unsupported schema version is rejected
14. Fixed replay delay works if implemented
15. Round-trip capture -> replay preserves message content
16. CLI success/failure behavior
"""

import asyncio
import json
from pathlib import Path
import time
import pytest

from module6 import (
    DEFAULT_STREAM_NAME,
    ContractValidationError,
    MessageCapture,
    MessageReplayer,
    MessageType,
    MockPublisher,
    MockSubscriber,
    NatsBus,
    ReplayStats,
    build_envelope,
    generate_synthetic_payload,
    get_topic,
    read_jsonl,
    replay_jsonl,
    serialize_jsonl,
    validate_message,
)
from module6.capture import run_capture_cli
from module6.replay import run_replay_cli


# ==============================================================================
# 1. FILE SAFETY & CONFIGURATION
# ==============================================================================

@pytest.mark.asyncio
async def test_capture_file_safety(nats_bus: NatsBus, tmp_path: Path):
    """File safety: prevent accidental overwriting of existing capture file."""
    target_file = tmp_path / "safety_test.jsonl"
    target_file.write_text("existing content\n", encoding="utf-8")

    # Rejection without overwrite/append
    with pytest.raises(FileExistsError):
        MessageCapture(bus=nats_bus, output_path=target_file, overwrite=False, append=False)

    # Allowed with overwrite=True
    cap_overwrite = MessageCapture(bus=nats_bus, output_path=target_file, overwrite=True)
    assert cap_overwrite.output_path == target_file

    # Allowed with append=True
    cap_append = MessageCapture(bus=nats_bus, output_path=target_file, append=True)
    assert cap_append.output_path == target_file


@pytest.mark.asyncio
async def test_capture_rejects_unauthorized_subject(nats_bus: NatsBus, tmp_path: Path):
    """MessageCapture must reject unauthorized, non-frozen subjects."""
    target_file = tmp_path / "bad_subj.jsonl"
    with pytest.raises(ValueError) as exc_info:
        MessageCapture(bus=nats_bus, output_path=target_file, subjects=["unauthorized.topic"])
    assert "unauthorized" in str(exc_info.value).lower()


# ==============================================================================
# 2. CAPTURE TESTS (Requirements 19.1 - 19.5)
# ==============================================================================

@pytest.mark.asyncio
async def test_capture_valid_message(nats_bus: NatsBus, tmp_path: Path):
    """1. Capture valid messages: captures a single valid message and flushes safely."""
    capture_file = tmp_path / "single_capture.jsonl"
    publisher = MockPublisher(nats_bus)
    msg = publisher.create_message(MessageType.SOURCE_FRAME, run_id="run-single-cap")

    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True)
    await capture.start()
    try:
        await nats_bus.publish(msg)
        for _ in range(20):
            if capture.captured_count == 1:
                break
            await asyncio.sleep(0.05)
    finally:
        await capture.stop()

    assert capture.captured_count == 1
    assert capture_file.exists()
    records = read_jsonl(capture_file)
    assert len(records) == 1
    assert records[0]["message_id"] == msg["message_id"]


@pytest.mark.asyncio
async def test_capture_multiple_messages(nats_bus: NatsBus, tmp_path: Path):
    """2. Capture multiple messages: captures a stream of multiple messages across subjects."""
    capture_file = tmp_path / "multi_capture.jsonl"
    publisher = MockPublisher(nats_bus)

    test_types = [
        MessageType.SOURCE_FRAME,
        MessageType.SOURCE_HEALTH,
        MessageType.UNIT_EVENT,
        MessageType.DOMAIN_ALERT,
        MessageType.RECOMMENDATION,
    ]
    messages = [publisher.create_message(mt, run_id="run-multi-cap") for mt in test_types]

    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True)
    await capture.start()
    try:
        for msg in messages:
            await nats_bus.publish(msg)
        for _ in range(30):
            if capture.captured_count == len(messages):
                break
            await asyncio.sleep(0.05)
    finally:
        await capture.stop()

    assert capture.captured_count == len(messages)
    records = read_jsonl(capture_file)
    assert len(records) == 5


@pytest.mark.asyncio
async def test_capture_preserves_order(nats_bus: NatsBus, tmp_path: Path):
    """3. Capture preserves order: captured messages are ordered exactly as published."""
    capture_file = tmp_path / "order_capture.jsonl"
    publisher = MockPublisher(nats_bus)

    ordered_types = [
        MessageType.SOURCE_FRAME,
        MessageType.UNIT_EVENT,
        MessageType.DOMAIN_ALERT,
        MessageType.RECOMMENDATION,
        MessageType.APPROVAL_DECISION,
    ]
    messages = [publisher.create_message(mt, run_id="run-order-cap") for mt in ordered_types]

    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True)
    await capture.start()
    try:
        for msg in messages:
            await nats_bus.publish(msg)
            await asyncio.sleep(0.02)
        for _ in range(30):
            if capture.captured_count == len(messages):
                break
            await asyncio.sleep(0.05)
    finally:
        await capture.stop()

    records = read_jsonl(capture_file)
    captured_types = [r["message_type"] for r in records]
    assert captured_types == [mt.value for mt in ordered_types]


@pytest.mark.asyncio
async def test_capture_preserves_message_ids(nats_bus: NatsBus, tmp_path: Path):
    """4. Capture preserves message IDs: captured records retain exact original UUIDs."""
    capture_file = tmp_path / "ids_capture.jsonl"
    publisher = MockPublisher(nats_bus)

    messages = [
        publisher.create_message(MessageType.UNIT_EVENT, seq=i, run_id="run-id-cap")
        for i in range(1, 4)
    ]
    expected_ids = [m["message_id"] for m in messages]

    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True)
    await capture.start()
    try:
        for msg in messages:
            await nats_bus.publish(msg)
        for _ in range(30):
            if capture.captured_count == 3:
                break
            await asyncio.sleep(0.05)
    finally:
        await capture.stop()

    records = read_jsonl(capture_file)
    captured_ids = [r["message_id"] for r in records]
    assert captured_ids == expected_ids


@pytest.mark.asyncio
async def test_capture_writes_valid_jsonl(nats_bus: NatsBus, tmp_path: Path):
    """5. Capture writes valid JSONL: outputs strict newline-delimited JSON passing validation."""
    capture_file = tmp_path / "valid_jsonl_capture.jsonl"
    publisher = MockPublisher(nats_bus)

    messages = [
        publisher.create_message(MessageType.SOURCE_FRAME, run_id="run-valid-cap"),
        publisher.create_message(MessageType.SERVICE_HEALTH, run_id="run-valid-cap"),
    ]

    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True, write_manifest=True)
    await capture.start()
    try:
        for msg in messages:
            await nats_bus.publish(msg)
        for _ in range(30):
            if capture.captured_count == 2:
                break
            await asyncio.sleep(0.05)
    finally:
        await capture.stop()

    # Raw file examination
    with open(capture_file, "r", encoding="utf-8") as f:
        raw_lines = f.readlines()

    assert len(raw_lines) == 2
    for line in raw_lines:
        assert line.endswith("\n")
        parsed = json.loads(line.strip())
        is_valid, errors = validate_message(parsed)
        assert is_valid is True
        assert errors == []

    # Manifest verification
    manifest_path = capture_file.with_suffix(".manifest.json")
    assert manifest_path.exists()
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    assert manifest["record_count"] == 2
    assert len(manifest["message_ids"]) == 2


# ==============================================================================
# 3. REPLAY TESTS (Requirements 19.6 - 19.10)
# ==============================================================================

@pytest.mark.asyncio
async def test_replay_reads_valid_jsonl(nats_bus: NatsBus, tmp_path: Path):
    """6. Replay reads valid JSONL: parses valid records and compiles accurate statistics."""
    jsonl_file = tmp_path / "replay_read.jsonl"
    publisher = MockPublisher(nats_bus)
    messages = [
        publisher.create_message(MessageType.SOURCE_FRAME),
        publisher.create_message(MessageType.UNIT_EVENT),
    ]
    jsonl_file.write_text("".join(serialize_jsonl(m) for m in messages), encoding="utf-8")

    stats = await replay_jsonl(input_path=jsonl_file, bus=nats_bus, dry_run=True)
    assert stats.total_records == 2
    assert stats.valid_records == 2
    assert stats.invalid_records == 0
    assert stats.message_types["SourceFrame"] == 1
    assert stats.message_types["UnitEvent"] == 1


@pytest.mark.asyncio
async def test_replay_preserves_order(nats_bus: NatsBus, tmp_path: Path):
    """7. Replay preserves order: publications match the recorded JSONL order."""
    jsonl_file = tmp_path / "replay_order.jsonl"
    publisher = MockPublisher(nats_bus)

    ordered_types = [
        MessageType.SOURCE_FRAME,
        MessageType.UNIT_EVENT,
        MessageType.DOMAIN_ALERT,
        MessageType.RECOMMENDATION,
    ]
    messages = [publisher.create_message(mt, run_id="run-rep-order") for mt in ordered_types]
    jsonl_file.write_text("".join(serialize_jsonl(m) for m in messages), encoding="utf-8")

    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe_all()

    stats = await replay_jsonl(input_path=jsonl_file, bus=nats_bus, delay=0.01)
    assert stats.published_records == 4

    received = await subscriber.wait_for_count(4, timeout=3.0)
    received_types = [m["message_type"] for m in received]
    assert received_types == [mt.value for mt in ordered_types]

    await subscriber.close()


@pytest.mark.asyncio
async def test_replay_preserves_message_ids(nats_bus: NatsBus, tmp_path: Path):
    """8. Replay preserves message IDs: replayed messages retain original message_id values."""
    jsonl_file = tmp_path / "replay_ids.jsonl"
    publisher = MockPublisher(nats_bus)

    messages = [
        publisher.create_message(MessageType.SOURCE_HEALTH, seq=i, run_id="run-rep-ids")
        for i in range(1, 4)
    ]
    expected_ids = [m["message_id"] for m in messages]
    jsonl_file.write_text("".join(serialize_jsonl(m) for m in messages), encoding="utf-8")

    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe_all()

    await replay_jsonl(input_path=jsonl_file, bus=nats_bus)
    received = await subscriber.wait_for_count(3, timeout=3.0)

    received_ids = [m["message_id"] for m in received]
    assert received_ids == expected_ids

    await subscriber.close()


@pytest.mark.asyncio
async def test_replay_preserves_payloads(nats_bus: NatsBus, tmp_path: Path):
    """9. Replay preserves payloads: replayed payloads are bit-for-bit identical to recorded ones."""
    jsonl_file = tmp_path / "replay_payloads.jsonl"
    publisher = MockPublisher(nats_bus)

    msg = publisher.create_message(
        MessageType.UNIT_EVENT,
        payload_overrides={"confidence": 0.887, "class_name": "special_vehicle"},
        run_id="run-rep-payload",
    )
    jsonl_file.write_text(serialize_jsonl(msg), encoding="utf-8")

    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe(subject=get_topic(MessageType.UNIT_EVENT))

    await replay_jsonl(input_path=jsonl_file, bus=nats_bus)
    received = await subscriber.wait_for_count(1, timeout=3.0)

    assert len(received) == 1
    assert received[0]["payload"] == msg["payload"]
    assert received[0]["payload"]["confidence"] == 0.887
    assert received[0]["payload"]["class_name"] == "special_vehicle"

    await subscriber.close()


@pytest.mark.asyncio
async def test_dry_run_performs_no_publish(nats_bus: NatsBus, tmp_path: Path):
    """10. Dry-run performs no publish: validates JSONL without publishing anything to NATS."""
    jsonl_file = tmp_path / "dry_run.jsonl"
    publisher = MockPublisher(nats_bus)

    messages = [
        publisher.create_message(MessageType.SOURCE_FRAME),
        publisher.create_message(MessageType.UNIT_EVENT),
    ]
    jsonl_file.write_text("".join(serialize_jsonl(m) for m in messages), encoding="utf-8")

    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe_all()

    # Dry-run execution
    stats = await replay_jsonl(input_path=jsonl_file, bus=None, dry_run=True)

    assert stats.total_records == 2
    assert stats.valid_records == 2
    assert stats.published_records == 0

    await asyncio.sleep(0.3)
    assert subscriber.count == 0

    await subscriber.close()


# ==============================================================================
# 4. ERROR HANDLING & NEGATIVE TESTS (Requirements 19.11 - 19.14)
# ==============================================================================

@pytest.mark.asyncio
async def test_invalid_jsonl_is_rejected(tmp_path: Path):
    """11. Invalid JSONL is rejected: handles malformed JSON lines with useful diagnostics."""
    jsonl_file = tmp_path / "malformed.jsonl"
    jsonl_file.write_text("{\"valid\": 1}\n{not valid json\n", encoding="utf-8")

    replayer = MessageReplayer(input_path=jsonl_file, dry_run=True, stop_on_error=False)
    stats = await replayer.replay()

    assert stats.total_records == 2
    assert stats.invalid_records == 2  # first is missing envelope, second is malformed JSON
    assert any("Malformed JSON" in err for err in stats.errors)

    # Strict mode raises ContractValidationError on line 1 or ValueError on malformed JSON
    replayer_strict = MessageReplayer(input_path=jsonl_file, dry_run=True, stop_on_error=True)
    with pytest.raises((ValueError, ContractValidationError)):
        await replayer_strict.replay()

    # Specifically test malformed JSON raises ValueError
    malformed_only = tmp_path / "only_malformed.jsonl"
    malformed_only.write_text("{not valid json\n", encoding="utf-8")
    replayer_malformed = MessageReplayer(input_path=malformed_only, dry_run=True, stop_on_error=True)
    with pytest.raises(ValueError) as exc_info:
        await replayer_malformed.replay()
    assert "Malformed JSON" in str(exc_info.value)


@pytest.mark.asyncio
async def test_invalid_message_is_rejected(tmp_path: Path):
    """12. Invalid message is rejected: rejects payloads and envelopes violating contract."""
    jsonl_file = tmp_path / "corrupt_payload.jsonl"
    valid_payload = generate_synthetic_payload(MessageType.UNIT_EVENT)

    corrupt_msg = {
        "message_id": "99999999-9999-9999-9999-999999999999",
        "message_type": "UnitEvent",
        "schema_version": "1.0.0",
        "run_id": "run-err",
        "producer": "module-2",
        "produced_at": "2026-09-23T12:00:00Z",
        "correlation_id": "corr-err",
        "causation_id": "caus-err",
        "payload": {"incomplete": "payload"},  # Missing required fields
    }
    jsonl_file.write_text(json.dumps(corrupt_msg) + "\n", encoding="utf-8")

    stats = await replay_jsonl(input_path=jsonl_file, dry_run=True, stop_on_error=False)
    assert stats.total_records == 1
    assert stats.invalid_records == 1
    assert stats.valid_records == 0
    assert any("Contract validation failed" in err for err in stats.errors)


@pytest.mark.asyncio
async def test_unsupported_schema_version_is_rejected(tmp_path: Path):
    """13. Unsupported schema version is rejected: halts on unauthorized schema version."""
    jsonl_file = tmp_path / "bad_version.jsonl"
    valid_payload = generate_synthetic_payload(MessageType.SOURCE_FRAME)

    bad_ver_msg = {
        "message_id": "88888888-8888-8888-8888-888888888888",
        "message_type": "SourceFrame",
        "schema_version": "v999.0",
        "run_id": "run-err-ver",
        "producer": "module-1",
        "produced_at": "2026-09-23T12:00:00Z",
        "correlation_id": "corr-ver",
        "causation_id": "caus-ver",
        "payload": valid_payload,
    }
    jsonl_file.write_text(json.dumps(bad_ver_msg) + "\n", encoding="utf-8")

    stats = await replay_jsonl(input_path=jsonl_file, dry_run=True, stop_on_error=False)
    assert stats.invalid_records == 1
    assert any("Unsupported schema version" in err for err in stats.errors)


@pytest.mark.asyncio
async def test_fixed_replay_delay_works(nats_bus: NatsBus, tmp_path: Path):
    """14. Fixed replay delay works: verifies inter-message delay is applied."""
    jsonl_file = tmp_path / "delay_test.jsonl"
    publisher = MockPublisher(nats_bus)
    messages = [
        publisher.create_message(MessageType.SOURCE_FRAME),
        publisher.create_message(MessageType.SOURCE_FRAME),
        publisher.create_message(MessageType.SOURCE_FRAME),
    ]
    jsonl_file.write_text("".join(serialize_jsonl(m) for m in messages), encoding="utf-8")

    start_time = time.monotonic()
    stats = await replay_jsonl(input_path=jsonl_file, bus=nats_bus, delay=0.15)
    elapsed = time.monotonic() - start_time

    assert stats.published_records == 3
    # 3 messages with 2 intervals of 0.15s delay should take at least ~0.28s
    assert elapsed >= 0.28


# ==============================================================================
# 5. ROUND-TRIP & DUPLICATE PRESERVATION (Requirements 19.15, 10)
# ==============================================================================

@pytest.mark.asyncio
async def test_round_trip_capture_replay_preserves_message_content(nats_bus: NatsBus, tmp_path: Path):
    """15. Round-trip capture -> replay preserves message content:

    Publisher -> NATS -> Capture -> JSONL -> Replay -> NATS -> Subscriber

    Compares all 9 envelope fields and the payload for complete equivalence.
    """
    capture_file = tmp_path / "round_trip_e2e.jsonl"
    publisher = MockPublisher(nats_bus)

    test_types = [
        MessageType.SOURCE_FRAME,
        MessageType.SOURCE_HEALTH,
        MessageType.UNIT_EVENT,
        MessageType.DOMAIN_ALERT,
        MessageType.RECOMMENDATION,
    ]
    original_messages = []
    for i, mt in enumerate(test_types):
        msg = publisher.create_message(
            message_type=mt,
            run_id="run-roundtrip-e2e",
            correlation_id=f"corr-rt-{i}",
            causation_id=f"caus-rt-{i}",
        )
        original_messages.append(msg)

    # 1. Capture live stream
    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True)
    await capture.start()

    for msg in original_messages:
        await nats_bus.publish(msg)

    for _ in range(30):
        if capture.captured_count == len(original_messages):
            break
        await asyncio.sleep(0.05)

    await capture.stop()
    assert capture.captured_count == len(original_messages)

    # 2. Replay to subscriber
    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe_all()

    replay_stats = await replay_jsonl(input_path=capture_file, bus=nats_bus, delay=0.02)
    assert replay_stats.published_records == 5

    received = await subscriber.wait_for_count(5, timeout=4.0)
    assert len(received) == 5

    # 3. Exhaustive comparison of every envelope property
    for orig, rep in zip(original_messages, received):
        assert rep["message_id"] == orig["message_id"]
        assert rep["message_type"] == orig["message_type"]
        assert rep["schema_version"] == orig["schema_version"]
        assert rep["run_id"] == orig["run_id"]
        assert rep["producer"] == orig["producer"]
        assert rep["produced_at"] == orig["produced_at"]
        assert rep["correlation_id"] == orig["correlation_id"]
        assert rep["causation_id"] == orig["causation_id"]
        assert rep["payload"] == orig["payload"]

    await subscriber.close()


@pytest.mark.asyncio
async def test_duplicate_replay_preserves_original_ids(nats_bus: NatsBus, tmp_path: Path):
    """Replaying the same JSONL file multiple times preserves the original message IDs without altering them."""
    dup_file = tmp_path / "dup_test.jsonl"
    publisher = MockPublisher(nats_bus)
    msg = publisher.create_message(MessageType.UNIT_EVENT, run_id="run-dup")
    dup_file.write_text(serialize_jsonl(msg), encoding="utf-8")

    subscriber = MockSubscriber(nats_bus)
    await subscriber.subscribe_all()

    # Replay twice
    await replay_jsonl(input_path=dup_file, bus=nats_bus)
    await replay_jsonl(input_path=dup_file, bus=nats_bus)

    received = await subscriber.wait_for_count(2, timeout=3.0)
    assert len(received) == 2
    assert received[0]["message_id"] == msg["message_id"]
    assert received[1]["message_id"] == msg["message_id"]

    await subscriber.close()


# ==============================================================================
# 6. CLI SUCCESS/FAILURE BEHAVIOR (Requirement 19.16)
# ==============================================================================

@pytest.mark.asyncio
async def test_cli_success_and_failure_behavior(nats_bus: NatsBus, tmp_path: Path):
    """16. CLI success/failure behavior: validates exit codes across various conditions."""
    sample_file = tmp_path / "cli_valid.jsonl"
    publisher = MockPublisher(nats_bus)
    msg = publisher.create_message(MessageType.SOURCE_FRAME)
    sample_file.write_text(serialize_jsonl(msg), encoding="utf-8")

    # Success: Dry-run valid file
    code_dry_run = await run_replay_cli(input_path=str(sample_file), dry_run=True)
    assert code_dry_run == 0

    # Failure: Replay missing file
    code_missing = await run_replay_cli(input_path="missing_file_abc.jsonl", dry_run=True)
    assert code_missing != 0

    # Failure: Replay corrupted file
    corrupt_file = tmp_path / "cli_corrupt.jsonl"
    corrupt_file.write_text("invalid json\n", encoding="utf-8")
    code_corrupt = await run_replay_cli(input_path=str(corrupt_file), dry_run=True)
    assert code_corrupt != 0

    # Success: Capture CLI with count limit
    cap_out = tmp_path / "cli_out.jsonl"
    capture_task = asyncio.create_task(
        run_capture_cli(
            output_path=str(cap_out),
            server=nats_bus.servers[0],
            count=1,
            timeout=3.0,
            overwrite=True,
        )
    )
    await asyncio.sleep(0.3)
    await nats_bus.publish(msg)
    cap_code = await capture_task
    assert cap_code == 0
    assert cap_out.exists()

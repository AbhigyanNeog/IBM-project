"""Unit and integration tests for Module 1 Integration Adapter (module1_adapter.py).

Verifies:
1. Valid SourceFrame publication and envelope wrapping.
2. Valid SourceHealth publication and null-reason transformation.
3. Strict schema validation enforcement.
4. Safe handling of malformed JSONL records.
5. Graceful handling of missing input files.
6. Duplicate event suppression (in-memory and checkpointed).
7. Restart and checkpoint persistence across adapter lifecycles.
8. Safe handling of incomplete trailing lines (in-flight writes).
9. NATS connection and publish failure resilience with offset preservation.
10. Preservation of frozen v1 contract schemas and subject topics.
11. End-to-end sync using actual Module 1 fixture data.
12. File truncation and rotation detection.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, List, Tuple
from unittest.mock import AsyncMock, MagicMock
import pytest

from module6.adapters.module1_adapter import (
    AdapterSyncSummary,
    Module1Adapter,
    Module1AdapterConfig,
)
from module6.errors import ContractValidationError
from module6.health_aggregator import HealthAggregator
from module6.registry import MessageType, get_topic
from module6.validator import validate_message


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------

@pytest.fixture
def temp_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def sample_source_frame_record() -> dict[str, Any]:
    return {
        "event_id": "2b8a60f3-5b9f-4b5a-a43c-ffbaf25630aa",
        "source_id": "replay-lab-01",
        "captured_at": "2026-09-25T09:30:12.123456Z",
        "received_at": "2026-09-25T09:26:22.213764Z",
        "frame_ref": "data/frames/replay-lab-01/000001.jpg",
        "sequence": 1,
        "checksum": "sha256:a2267a1945e21de4216e1f274c6e676e614d1ca8addcc3bd77f6074afa4df5ed",
        "authorization_status": "authorized",
        "schema_version": "v1",
    }


@pytest.fixture
def sample_source_health_record() -> dict[str, Any]:
    return {
        "event_id": "1525d8fd-6ff2-4331-ae27-55f8967d4ce1",
        "source_id": "replay-lab-01",
        "state": "active",
        "last_seen": "2026-09-25T09:26:22.247357Z",
        "frame_rate": 1.0,
        "time_offset_ms": -229909.692,
        "drop_count": 0,
        "reason": None,  # Module 1 produces null when nominal
    }


# -----------------------------------------------------------------------------
# Tests: Record Conversion and Schema Validation
# -----------------------------------------------------------------------------

def test_identify_record_type(
    sample_source_frame_record: dict[str, Any],
    sample_source_health_record: dict[str, Any],
):
    """Test heuristic identification of record types from JSON structures."""
    assert (
        Module1Adapter.identify_record_type(sample_source_frame_record)
        == MessageType.SOURCE_FRAME
    )
    assert (
        Module1Adapter.identify_record_type(sample_source_health_record)
        == MessageType.SOURCE_HEALTH
    )

    # Unknown structure defaults cleanly
    unknown = {"random_key": "random_value"}
    assert Module1Adapter.identify_record_type(unknown) is None
    assert (
        Module1Adapter.identify_record_type(unknown, default_type=MessageType.SOURCE_FRAME)
        == MessageType.SOURCE_FRAME
    )


def test_source_health_transformation_reason_null_to_string(
    sample_source_health_record: dict[str, Any],
):
    """Test that SourceHealth with reason: null is transformed to an empty string."""
    transformed = Module1Adapter.transform_payload(
        sample_source_health_record, MessageType.SOURCE_HEALTH
    )
    assert transformed["reason"] == ""
    assert isinstance(transformed["reason"], str)

    # When reason is provided, preserve string value
    sample_with_reason = dict(sample_source_health_record)
    sample_with_reason["reason"] = "Clock drift detected"
    transformed_with_reason = Module1Adapter.transform_payload(
        sample_with_reason, MessageType.SOURCE_HEALTH
    )
    assert transformed_with_reason["reason"] == "Clock drift detected"


def test_valid_source_frame_conversion_and_envelope(
    sample_source_frame_record: dict[str, Any],
    temp_dir: Path,
):
    """Test SourceFrame conversion into valid CommonMessageEnvelope."""
    config = Module1AdapterConfig(
        checkpoint_path=temp_dir / "ckpt.json",
        run_id="run-test-frame",
    )
    adapter = Module1Adapter(config=config)
    payload = adapter.transform_payload(sample_source_frame_record, MessageType.SOURCE_FRAME)
    envelope = adapter.convert_to_envelope(payload, MessageType.SOURCE_FRAME)

    assert envelope["message_type"] == "SourceFrame"
    assert envelope["producer"] == "Module 1"
    assert envelope["run_id"] == "run-test-frame"
    assert envelope["correlation_id"] == sample_source_frame_record["event_id"]
    assert envelope["causation_id"] == sample_source_frame_record["event_id"]
    assert envelope["payload"] == payload

    # Strict schema validation check
    validate_message(envelope, raise_on_error=True)


def test_valid_source_health_conversion_and_envelope(
    sample_source_health_record: dict[str, Any],
    temp_dir: Path,
):
    """Test SourceHealth conversion into valid CommonMessageEnvelope after transformation."""
    config = Module1AdapterConfig(
        checkpoint_path=temp_dir / "ckpt.json",
        run_id="run-test-health",
    )
    adapter = Module1Adapter(config=config)
    payload = adapter.transform_payload(sample_source_health_record, MessageType.SOURCE_HEALTH)
    envelope = adapter.convert_to_envelope(payload, MessageType.SOURCE_HEALTH)

    assert envelope["message_type"] == "SourceHealth"
    assert envelope["payload"]["reason"] == ""
    assert envelope["correlation_id"] == sample_source_health_record["event_id"]

    # Strict schema validation check
    validate_message(envelope, raise_on_error=True)


def test_schema_validation_rejection_of_invalid_payload(
    sample_source_frame_record: dict[str, Any],
    temp_dir: Path,
):
    """Test that records missing required fields raise ContractValidationError."""
    config = Module1AdapterConfig(checkpoint_path=temp_dir / "ckpt.json")
    adapter = Module1Adapter(config=config)

    # Invalidate by removing required 'frame_ref'
    corrupt_payload = dict(sample_source_frame_record)
    del corrupt_payload["frame_ref"]

    with pytest.raises(ContractValidationError):
        adapter.convert_to_envelope(corrupt_payload, MessageType.SOURCE_FRAME)


# -----------------------------------------------------------------------------
# Tests: File Reading, Checkpoints, and Trailing Lines
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_single_pass_sync_with_mock_publisher(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
    sample_source_health_record: dict[str, Any],
):
    """Test processing a batch of records from both streams and updating checkpoint."""
    events_file = temp_dir / "events.jsonl"
    health_file = temp_dir / "health.jsonl"
    ckpt_file = temp_dir / "checkpoint.json"

    # Write input files
    events_file.write_text(json.dumps(sample_source_frame_record) + "\n", encoding="utf-8")
    health_file.write_text(json.dumps(sample_source_health_record) + "\n", encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=health_file,
        checkpoint_path=ckpt_file,
    )
    adapter = Module1Adapter(config=config)

    published_messages: List[Tuple[dict[str, Any], str]] = []

    async def mock_publish(envelope: dict[str, Any], subject: str):
        published_messages.append((envelope, subject))

    summary = await adapter.sync_once(publish_fn=mock_publish)

    assert summary.total_read == 2
    assert summary.total_published == 2
    assert summary.total_duplicates == 0
    assert summary.total_malformed == 0
    assert summary.total_validation_errors == 0
    assert summary.total_publish_errors == 0

    assert len(published_messages) == 2
    subjects = [sub for _, sub in published_messages]
    assert "hev.v1.source.frame" in subjects
    assert "hev.v1.source.health" in subjects

    # Verify checkpoint was persisted
    assert ckpt_file.exists()
    ckpt_data = json.loads(ckpt_file.read_text(encoding="utf-8"))
    assert len(ckpt_data["files"]) == 2
    assert sample_source_frame_record["event_id"] in ckpt_data["recent_event_ids"]
    assert sample_source_health_record["event_id"] in ckpt_data["recent_event_ids"]


@pytest.mark.asyncio
async def test_duplicate_prevention_on_second_sync(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
):
    """Test that a second sync pass with no new lines publishes 0 messages."""
    events_file = temp_dir / "events.jsonl"
    events_file.write_text(json.dumps(sample_source_frame_record) + "\n", encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=temp_dir / "nonexistent_health.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    published = []

    async def mock_pub(msg, subj):
        published.append(msg)

    # First pass: processes 1 record
    s1 = await adapter.sync_once(publish_fn=mock_pub)
    assert s1.total_published == 1
    assert len(published) == 1

    # Second pass: offset is already at EOF -> 0 published
    s2 = await adapter.sync_once(publish_fn=mock_pub)
    assert s2.total_read == 0
    assert s2.total_published == 0
    assert len(published) == 1


@pytest.mark.asyncio
async def test_restart_resumes_from_checkpoint(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
):
    """Test that a new adapter instance restores offset from checkpoint and does not re-read."""
    events_file = temp_dir / "events.jsonl"
    ckpt_file = temp_dir / "ckpt.json"

    events_file.write_text(json.dumps(sample_source_frame_record) + "\n", encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=temp_dir / "none.jsonl",
        checkpoint_path=ckpt_file,
    )

    published = []

    async def mock_pub(msg, subj):
        published.append(msg)

    # Instance 1 processes record and saves checkpoint
    adapter1 = Module1Adapter(config=config)
    await adapter1.sync_once(publish_fn=mock_pub)
    assert len(published) == 1

    # Instance 2 starts with same checkpoint
    adapter2 = Module1Adapter(config=config)
    s2 = await adapter2.sync_once(publish_fn=mock_pub)
    assert s2.total_read == 0
    assert s2.total_published == 0
    assert len(published) == 1

    # Now append a second record to events_file
    rec2 = dict(sample_source_frame_record)
    rec2["event_id"] = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
    rec2["sequence"] = 2
    with open(events_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec2) + "\n")

    # Instance 2 processes only the newly appended record
    s3 = await adapter2.sync_once(publish_fn=mock_pub)
    assert s3.total_published == 1
    assert len(published) == 2


@pytest.mark.asyncio
async def test_incomplete_trailing_line_held_until_complete(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
):
    """Test that incomplete lines without a trailing newline are held until finished."""
    events_file = temp_dir / "events.jsonl"
    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=temp_dir / "none.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    published = []

    async def mock_pub(msg, subj):
        published.append(msg)

    # 1. Write an incomplete record (NO newline at the end)
    incomplete_line = json.dumps(sample_source_frame_record)[:50]
    events_file.write_bytes(incomplete_line.encode("utf-8"))

    s1 = await adapter.sync_once(publish_fn=mock_pub)
    assert s1.total_read == 0
    assert s1.total_published == 0
    assert len(published) == 0

    # 2. Complete the write with full line and newline
    events_file.write_bytes(
        (json.dumps(sample_source_frame_record) + "\n").encode("utf-8")
    )

    s2 = await adapter.sync_once(publish_fn=mock_pub)
    assert s2.total_read == 1
    assert s2.total_published == 1
    assert len(published) == 1


@pytest.mark.asyncio
async def test_malformed_records_logged_and_skipped(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
):
    """Test that corrupt JSON lines are counted under malformed_records and skipped."""
    events_file = temp_dir / "events.jsonl"
    lines = [
        "not a json object\n",
        '{"broken": "json\n',
        "12345\n",
        json.dumps(sample_source_frame_record) + "\n",
    ]
    events_file.write_text("".join(lines), encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=temp_dir / "none.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    published = []

    async def mock_pub(msg, subj):
        published.append(msg)

    summary = await adapter.sync_once(publish_fn=mock_pub)
    assert summary.total_malformed == 3
    assert summary.total_published == 1
    assert len(published) == 1


@pytest.mark.asyncio
async def test_missing_files_graceful(temp_dir: Path):
    """Test that missing input files do not crash the adapter."""
    config = Module1AdapterConfig(
        events_path=temp_dir / "does_not_exist_events.jsonl",
        health_path=temp_dir / "does_not_exist_health.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    summary = await adapter.sync_once()
    assert summary.total_read == 0
    assert summary.total_published == 0
    assert summary.total_publish_errors == 0


@pytest.mark.asyncio
async def test_publish_failure_preserves_offset_for_retry(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
):
    """Test that a NATS publish exception does not advance the offset past the failing record."""
    events_file = temp_dir / "events.jsonl"
    events_file.write_text(json.dumps(sample_source_frame_record) + "\n", encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=temp_dir / "none.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    fail_call = True

    async def flaky_publish(msg, subj):
        nonlocal fail_call
        if fail_call:
            raise ConnectionError("Simulated NATS broker disconnected")
        return MagicMock(seq=1)

    # First attempt: publish fails
    s1 = await adapter.sync_once(publish_fn=flaky_publish)
    assert s1.total_publish_errors == 1
    assert s1.total_published == 0

    # Ensure offset was NOT advanced
    state = adapter._file_states[adapter._get_state_key(events_file)]
    assert state.offset == 0

    # Second attempt: publish succeeds
    fail_call = False
    s2 = await adapter.sync_once(publish_fn=flaky_publish)
    assert s2.total_publish_errors == 0
    assert s2.total_published == 1
    assert state.offset > 0


@pytest.mark.asyncio
async def test_file_truncation_resets_offset_safely(
    temp_dir: Path,
    sample_source_frame_record: dict[str, Any],
):
    """Test that file truncation or log rotation is detected and offset is safely reset."""
    events_file = temp_dir / "events.jsonl"
    # Write 5 lines
    lines = [
        json.dumps({**sample_source_frame_record, "event_id": f"id-{i}", "sequence": i}) + "\n"
        for i in range(5)
    ]
    events_file.write_text("".join(lines), encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=events_file,
        health_path=temp_dir / "none.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    published = []

    async def mock_pub(msg, subj):
        published.append(msg)

    # Read all 5 lines
    s1 = await adapter.sync_once(publish_fn=mock_pub)
    assert s1.total_published == 5

    # Truncate file to just 1 line with a new event_id
    new_record = {
        **sample_source_frame_record,
        "event_id": "new-after-truncation-id",
        "sequence": 100,
    }
    events_file.write_text(json.dumps(new_record) + "\n", encoding="utf-8")

    # Adapter detects file size shrank below old offset -> resets offset to 0 and reads new record
    s2 = await adapter.sync_once(publish_fn=mock_pub)
    assert s2.total_published == 1
    assert len(published) == 6


@pytest.mark.asyncio
async def test_sync_with_real_module1_sample_data(temp_dir: Path):
    """Test processing first 10 records from actual Module 1 files if present."""
    workspace_root = Path(__file__).resolve().parents[2]
    real_events = workspace_root / "Module 1" / "data" / "events.jsonl"
    real_health = workspace_root / "Module 1" / "data" / "source_health.jsonl"

    if not real_events.exists() or not real_health.exists():
        pytest.skip("Module 1 actual data files not present in workspace.")

    # Create temporary copies of first 5 lines
    test_events = temp_dir / "events.jsonl"
    test_health = temp_dir / "health.jsonl"

    with open(real_events, "r", encoding="utf-8") as f:
        first_events = [f.readline() for _ in range(5)]
    with open(real_health, "r", encoding="utf-8") as f:
        first_health = [f.readline() for _ in range(5)]

    test_events.write_text("".join(first_events), encoding="utf-8")
    test_health.write_text("".join(first_health), encoding="utf-8")

    config = Module1AdapterConfig(
        events_path=test_events,
        health_path=test_health,
        checkpoint_path=temp_dir / "real_ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    published_messages = []

    async def mock_pub(msg, subj):
        published_messages.append((msg, subj))

    summary = await adapter.sync_once(publish_fn=mock_pub)

    assert summary.total_read == 10
    assert summary.total_published == 10
    assert summary.total_validation_errors == 0
    assert summary.total_malformed == 0
    assert len(published_messages) == 10

    # Verify all published messages are valid CommonMessageEnvelopes
    for env, subj in published_messages:
        validate_message(env, raise_on_error=True)
        if env["message_type"] == "SourceFrame":
            assert subj == "hev.v1.source.frame"
        elif env["message_type"] == "SourceHealth":
            assert subj == "hev.v1.source.health"
            assert isinstance(env["payload"]["reason"], str)


@pytest.mark.asyncio
async def test_service_health_publication_and_schema_validation(temp_dir: Path):
    """Verify that Module 1 adapter generates valid ServiceHealth envelopes."""
    config = Module1AdapterConfig(
        events_path=temp_dir / "events.jsonl",
        health_path=temp_dir / "health.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    health_env = await adapter.publish_health(state="healthy")

    validate_message(health_env, raise_on_error=True)
    assert health_env["message_type"] == "ServiceHealth"
    assert health_env["producer"] == "Module 1"

    payload = health_env["payload"]
    assert payload["service_id"] == "module-1"
    assert payload["state"] == "healthy"
    assert "subsystem" in payload["details"]


@pytest.mark.asyncio
async def test_service_health_consumed_by_module6_health_aggregator(temp_dir: Path):
    """Verify that ServiceHealth from Module 1 is accepted by HealthAggregator."""
    config = Module1AdapterConfig(
        events_path=temp_dir / "events.jsonl",
        health_path=temp_dir / "health.jsonl",
        checkpoint_path=temp_dir / "ckpt.json",
    )
    adapter = Module1Adapter(config=config)

    health_env = await adapter.publish_health(state="healthy")

    agg = HealthAggregator()
    accepted = agg.process_message(health_env)
    assert accepted is True, "HealthAggregator must accept validated ServiceHealth from Module 1"

    snapshot = agg.get_snapshot()
    assert "module-1" in snapshot
    assert snapshot["module-1"]["state"] == "healthy"


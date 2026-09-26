"""Unit tests for JSON Lines serialization, deserialization, and deterministic output."""

import json
from pathlib import Path
import pytest

from module6 import (
    MessageType,
    build_envelope,
    deserialize_jsonl,
    read_jsonl,
    serialize_jsonl,
    write_jsonl,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1"


def test_serialize_and_deserialize_single_message():
    """Verify single message can be serialized to JSONL and restored identically."""
    with open(FIXTURES_DIR / "valid" / "envelope_valid.json", "r", encoding="utf-8") as f:
        original = json.load(f)

    jsonl_output = serialize_jsonl(original)
    assert jsonl_output.endswith("\n")
    assert "\n" not in jsonl_output.rstrip("\n")

    restored = deserialize_jsonl(jsonl_output)
    assert len(restored) == 1
    assert restored[0] == original


def test_serialize_multiple_messages_roundtrip():
    """Verify list of distinct messages round-trips with full fidelity."""
    msg1 = build_envelope(
        message_type=MessageType.SOURCE_HEALTH,
        payload={"event_id": "sh-1", "source_id": "s1", "state": "HEALTHY", "last_seen": "2026-09-23T12:00:00Z", "frame_rate": 30.0, "time_offset_ms": 1.0, "drop_count": 0, "reason": "ok"},
        producer="module-1",
        run_id="run-multi-1",
        correlation_id="corr-aaa-111",
        causation_id="cause-bbb-222",
    )
    msg2 = build_envelope(
        message_type=MessageType.SERVICE_HEALTH,
        payload={"event_id": "shl-1", "service_id": "srv1", "state": "HEALTHY", "version": "1.0", "checked_at": "2026-09-23T12:00:00Z", "details": {}},
        producer="module-6",
        run_id="run-multi-1",
        correlation_id="corr-aaa-111",
        causation_id=msg1["message_id"],
    )

    jsonl_str = serialize_jsonl([msg1, msg2])
    restored = deserialize_jsonl(jsonl_str)

    assert len(restored) == 2
    assert restored[0] == msg1
    assert restored[1] == msg2
    assert restored[0]["correlation_id"] == "corr-aaa-111"
    assert restored[1]["causation_id"] == msg1["message_id"]


def test_deterministic_serialization():
    """Verify sort_keys produces deterministic, identical byte streams regardless of dict insertion order."""
    record_a = {"z_field": 10, "a_field": 20, "m_field": {"y": 1, "b": 2}}
    record_b = {"a_field": 20, "m_field": {"b": 2, "y": 1}, "z_field": 10}

    out_a = serialize_jsonl(record_a, sort_keys=True)
    out_b = serialize_jsonl(record_b, sort_keys=True)

    assert out_a == out_b
    assert out_a.strip() == '{"a_field":20,"m_field":{"b":2,"y":1},"z_field":10}'


def test_file_write_and_read(tmp_path):
    """Verify write_jsonl and read_jsonl preserve records across file I/O."""
    target_file = tmp_path / "audit_log.jsonl"

    with open(FIXTURES_DIR / "valid" / "envelope_valid.json", "r", encoding="utf-8") as f:
        msg = json.load(f)

    count = write_jsonl(target_file, [msg])
    assert count == 1
    assert target_file.exists()

    loaded = read_jsonl(target_file)
    assert len(loaded) == 1
    assert loaded[0] == msg


def test_deserialize_handles_empty_lines_and_whitespace():
    """Verify deserializer tolerates blank lines and extra whitespace."""
    raw = '\n{"msg": 1}\n\n   \n{"msg": 2}\n'
    records = deserialize_jsonl(raw)
    assert len(records) == 2
    assert records[0] == {"msg": 1}
    assert records[1] == {"msg": 2}


def test_deserialize_invalid_json_raises():
    """Verify deserializer raises a helpful ValueError on syntax errors."""
    raw = '{"valid": true}\n{not valid json}\n'
    with pytest.raises(ValueError) as exc_info:
        deserialize_jsonl(raw)
    assert "Invalid JSON at line 2" in str(exc_info.value)

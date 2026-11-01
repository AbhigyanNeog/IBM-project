"""
Tests verifying Review A integration points between Module 1 and Module 2.
"""

import json
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from schemas import BoundingRegion, Envelope, SourceFrame, UnitEvent, wrap
from unit_ai_service import iter_source_frames, run


def test_unit_event_source_id_and_attributes():
    """Point 1 & 5: UnitEvent contains source_id and structured attributes."""
    ue = UnitEvent(
        parent_frame_id="frame-123",
        source_id="cam-lab-01",
        model_id="yolov8n",
        model_hash="sha256:" + "a" * 64,
        **{"class": "chair"},
        track_id="cam-lab-01-track-1",
        confidence=0.92,
        region=BoundingRegion(x=0.1, y=0.1, width=0.4, height=0.4),
        local_condition="restricted_zone_entry",
        attributes={"local_condition": "restricted_zone_entry", "restricted_access": True},
    )
    dumped = ue.model_dump(by_alias=True)
    assert dumped["source_id"] == "cam-lab-01"
    assert dumped["parent_frame_id"] == "frame-123"
    assert dumped["class"] == "chair"
    assert dumped["local_condition"] == "restricted_zone_entry"
    assert dumped["attributes"]["restricted_access"] is True
    assert dumped["attributes"]["local_condition"] == "restricted_zone_entry"


def test_iter_source_frames_accepts_raw_source_frame_dict(tmp_path):
    """Point 2: iter_source_frames accepts raw SourceFrame JSON dictionaries without envelope."""
    raw_frame = {
        "event_id": "frame-raw-001",
        "source_id": "cam-replay-01",
        "captured_at": "2026-11-01T12:00:00.000Z",
        "received_at": "2026-11-01T12:00:00.010Z",
        "frame_ref": "data/frames/replay-lab-01/000001.jpg",
        "sequence": 1,
        "checksum": "sha256:" + "0" * 64,
        "authorization_status": "authorized",
        "schema_version": "v1",
    }
    test_file = tmp_path / "raw_events.jsonl"
    test_file.write_text(json.dumps(raw_frame) + "\n", encoding="utf-8")

    envelopes = list(iter_source_frames("cam-replay-01", input_path=test_file))
    assert len(envelopes) == 1
    env = envelopes[0]
    assert env.message_type == "SourceFrame"
    assert env.producer == "cam-replay-01"
    assert env.payload["event_id"] == "frame-raw-001"
    assert env.payload["source_id"] == "cam-replay-01"
    assert env.payload["schema_version"] == "v1"


def test_iter_source_frames_accepts_wrapped_envelope(tmp_path):
    """Point 2: iter_source_frames accepts standard pre-wrapped Envelope JSON."""
    raw_frame = {
        "event_id": "frame-env-001",
        "source_id": "cam-wrapped-01",
        "captured_at": "2026-11-01T12:00:00.000Z",
        "received_at": "2026-11-01T12:00:00.010Z",
        "frame_ref": "data/frames/replay-lab-01/000001.jpg",
        "sequence": 1,
        "checksum": "sha256:" + "0" * 64,
        "authorization_status": "authorized",
        "schema_version": "1.0.0",
    }
    wrapped = {
        "message_id": "msg-001",
        "message_type": "SourceFrame",
        "schema_version": "1.0.0",
        "run_id": "run-test",
        "producer": "module1",
        "produced_at": "2026-11-01T12:00:00.000Z",
        "payload": raw_frame,
    }
    test_file = tmp_path / "wrapped_events.jsonl"
    test_file.write_text(json.dumps(wrapped) + "\n", encoding="utf-8")

    envelopes = list(iter_source_frames("cam-wrapped-01", input_path=test_file))
    assert len(envelopes) == 1
    assert envelopes[0].message_id == "msg-001"
    assert envelopes[0].payload["event_id"] == "frame-env-001"


def test_schema_version_v1_compatibility():
    """Point 7: Schema version 'v1' is safely accepted by SourceFrame contract."""
    raw_frame = {
        "event_id": "frame-v1-001",
        "source_id": "cam-01",
        "captured_at": "2026-11-01T12:00:00.000Z",
        "received_at": "2026-11-01T12:00:00.010Z",
        "frame_ref": "data/frames/replay-lab-01/000001.jpg",
        "sequence": 1,
        "checksum": "sha256:" + "b" * 64,
        "authorization_status": "authorized",
        "schema_version": "v1",
    }
    sf = SourceFrame(**raw_frame)
    assert sf.schema_version == "v1"
    assert sf.event_id == "frame-v1-001"


def test_no_binaries_in_unit_event():
    """Point 10: Ensures no binary image data or base64 images exist in UnitEvent payload."""
    ue = UnitEvent(
        parent_frame_id="frame-123",
        source_id="cam-01",
        model_id="yolov8n",
        model_hash="sha256:" + "c" * 64,
        **{"class": "bottle"},
        track_id="cam-01-track-5",
        confidence=0.88,
        region=BoundingRegion(x=0.2, y=0.2, width=0.1, height=0.2),
    )
    serialized = json.dumps(ue.model_dump(by_alias=True))
    assert len(serialized) < 1000, "Serialized UnitEvent should be small metadata, not binary image"
    assert "data:image" not in serialized
    assert "base64" not in serialized


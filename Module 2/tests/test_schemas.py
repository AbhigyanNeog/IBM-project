"""
Run with: pytest tests/

These tests don't need a camera, GPU, or downloaded model weights -- they
check the parts of Module 2 you can (and should) verify on Day 1-2 before
any detector is wired up.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from pydantic import ValidationError

from schemas import SourceFrame, UnitEvent, BoundingRegion, wrap, new_id
from detector import Detection
from tracker import IOUTracker


def test_valid_source_frame_parses():
    sf = SourceFrame(
        event_id=new_id(),
        source_id="cam-1",
        captured_at="2026-09-24T10:00:00.000Z",
        received_at="2026-09-24T10:00:00.050Z",
        frame_ref="data/frames/cam-1/000000.jpg",
        sequence=0,
        checksum="sha256:" + "a" * 64,
        authorization_status="authorized",
    )
    assert sf.source_id == "cam-1"


def test_bad_checksum_rejected():
    with pytest.raises(ValidationError):
        SourceFrame(
            event_id=new_id(),
            source_id="cam-1",
            captured_at="2026-09-24T10:00:00.000Z",
            received_at="2026-09-24T10:00:00.050Z",
            frame_ref="x.jpg",
            sequence=0,
            checksum="not-a-real-checksum",
            authorization_status="authorized",
        )


def test_unit_event_confidence_bounds():
    region = BoundingRegion(x=0.1, y=0.1, width=0.2, height=0.2)
    with pytest.raises(ValidationError):
        UnitEvent(
            parent_frame_id=new_id(),
            model_id="yolov8n:0.35",
            model_hash="sha256:" + "b" * 64,
            **{"class": "bottle"},
            track_id="cam-1-r1-abc123",
            confidence=1.5,  # invalid
            region=region,
        )


def test_unit_event_round_trips_through_envelope():
    region = BoundingRegion(x=0.1, y=0.1, width=0.2, height=0.2)
    ue = UnitEvent(
        parent_frame_id=new_id(),
        model_id="yolov8n:0.35",
        model_hash="sha256:" + "c" * 64,
        **{"class": "chair"},
        track_id="cam-1-r1-abc123",
        confidence=0.9,
        region=region,
    )
    envelope = wrap(ue, message_type="UnitEvent", run_id="run-1", producer="module2-unit-ai")
    assert envelope.payload["class"] == "chair"
    assert envelope.message_type == "UnitEvent"


def test_tracker_assigns_stable_id_across_frames():
    tracker = IOUTracker(source_id="cam-test")
    det1 = Detection(class_name="bottle", confidence=0.9, x=0.1, y=0.1, width=0.1, height=0.1)
    assigned1 = tracker.update([det1])
    track_id_1 = assigned1[0][1]

    # same object, moved slightly -> should keep the same track_id
    det2 = Detection(class_name="bottle", confidence=0.88, x=0.11, y=0.1, width=0.1, height=0.1)
    assigned2 = tracker.update([det2])
    track_id_2 = assigned2[0][1]

    assert track_id_1 == track_id_2


def test_tracker_restart_never_reuses_ids():
    tracker_a = IOUTracker(source_id="cam-restart-test")
    det = Detection(class_name="bottle", confidence=0.9, x=0.1, y=0.1, width=0.1, height=0.1)
    id_before = tracker_a.update([det])[0][1]

    # simulate a process restart: new tracker instance, same source_id
    tracker_b = IOUTracker(source_id="cam-restart-test")
    id_after = tracker_b.update([det])[0][1]

    assert id_before != id_after

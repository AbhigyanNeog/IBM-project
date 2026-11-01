"""
Unit tests for SQLite persistent storage in Module 2.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from database import Database
from schemas import BoundingRegion, UnitEvent, new_id


def test_database_persistence_and_restart(tmp_path):
    db_file = tmp_path / "test_persistence.db"
    
    # 1. Initialize DB and insert records
    db1 = Database(db_path=db_file)
    event_id = new_id()
    parent_frame_id = new_id()
    track_id = "cam-test-r1-0001"
    
    db1.save_observation(
        event_id=event_id,
        source_id="cam-test",
        parent_frame_id=parent_frame_id,
        class_name="bottle",
        confidence=0.91,
        x=0.1, y=0.2, w=0.3, h=0.4
    )
    
    db1.save_track(
        track_id=track_id,
        source_id="cam-test",
        class_name="bottle",
        first_seen="2026-10-30T10:00:00Z",
        last_seen="2026-10-30T10:00:05Z",
        hits=5,
        misses=0,
        velocity=0.045,
        direction=45.0,
        history=[{"x": 0.1, "y": 0.2}]
    )
    
    ue = UnitEvent(
        event_id=event_id,
        parent_frame_id=parent_frame_id,
        source_id="cam-test",
        model_id="yolov8n:0.35:cpu",
        model_hash="sha256:" + "0" * 64,
        **{"class": "bottle"},
        track_id=track_id,
        confidence=0.91,
        region=BoundingRegion(x=0.1, y=0.2, width=0.3, height=0.4),
        position={"center_x": 0.25, "center_y": 0.4},
        velocity=0.045,
        direction=45.0,
    )
    db1.save_unit_event(ue)
    
    del db1  # Simulate process shutdown / crash
    
    # 2. Simulate application restart: reconnect to SQLite database
    db2 = Database(db_path=db_file)
    
    obs = db2.get_observations(source_id="cam-test")
    assert len(obs) == 1
    assert obs[0]["class_name"] == "bottle"
    assert obs[0]["confidence"] == pytest.approx(0.91)
    
    tracks = db2.get_tracks(source_id="cam-test")
    assert len(tracks) == 1
    assert tracks[0]["track_id"] == track_id
    assert tracks[0]["direction"] == 45.0
    assert len(tracks[0]["history"]) == 1
    
    events = db2.get_events(source_id="cam-test")
    assert len(events) == 1
    assert events[0]["event_id"] == event_id
    assert events[0]["parent_frame_id"] == parent_frame_id
    assert events[0]["class_name"] == "bottle"
    assert events[0]["velocity"] == 0.045


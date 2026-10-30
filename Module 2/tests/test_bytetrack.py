"""
Unit tests for ByteTracker in Module 2.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from detector import Detection
from tracker import ByteTracker


def test_bytetracker_basic_tracking_and_history():
    tracker = ByteTracker(source_id="cam-test", max_misses=5)

    # Frame 1: Detection at (0.2, 0.2)
    d1 = [Detection(class_name="bottle", confidence=0.85, x=0.2, y=0.2, width=0.1, height=0.2)]
    t1 = tracker.update(d1, frame_idx=1)
    assert len(t1) == 1
    track_id = t1[0].track_id
    assert track_id.startswith("cam-test")
    assert len(t1[0].history) == 1
    assert t1[0].velocity == 0.0

    # Frame 2: Object moves right to (0.3, 0.2)
    d2 = [Detection(class_name="bottle", confidence=0.82, x=0.3, y=0.2, width=0.1, height=0.2)]
    t2 = tracker.update(d2, frame_idx=2)
    assert len(t2) == 1
    assert t2[0].track_id == track_id  # Stable track ID
    assert len(t2[0].history) == 2
    assert t2[0].velocity > 0.05
    # Moving directly right (+x in image coordinates) -> direction around 0 degrees
    assert abs(t2[0].direction - 0.0) < 5.0 or abs(t2[0].direction - 360.0) < 5.0


def test_bytetracker_two_stage_low_conf_recovery():
    tracker = ByteTracker(source_id="cam-test", high_thresh=0.5, low_thresh=0.15)

    # Frame 1: High confidence detection
    d1 = [Detection(class_name="chair", confidence=0.9, x=0.5, y=0.5, width=0.2, height=0.2)]
    t1 = tracker.update(d1, frame_idx=1)
    track_id = t1[0].track_id

    # Frame 2: Low confidence detection (e.g. occlusion or blur at conf=0.25)
    d2 = [Detection(class_name="chair", confidence=0.25, x=0.51, y=0.51, width=0.2, height=0.2)]
    t2 = tracker.update(d2, frame_idx=2)
    assert len(t2) == 1
    assert t2[0].track_id == track_id  # Recovered by Stage 2 matching


def test_bytetracker_temporary_loss_and_recovery():
    tracker = ByteTracker(source_id="cam-test", max_misses=3)

    # Frame 1
    d1 = [Detection(class_name="bottle", confidence=0.88, x=0.4, y=0.4, width=0.1, height=0.1)]
    t1 = tracker.update(d1, frame_idx=1)
    track_id = t1[0].track_id

    # Frame 2: Occlusion, no detections
    t2 = tracker.update([], frame_idx=2)
    assert len(t2) == 0
    assert len(tracker.tracked_objects) == 1
    assert tracker.tracked_objects[0].misses == 1

    # Frame 3: Object reappears
    d3 = [Detection(class_name="bottle", confidence=0.85, x=0.41, y=0.41, width=0.1, height=0.1)]
    t3 = tracker.update(d3, frame_idx=3)
    assert len(t3) == 1
    assert t3[0].track_id == track_id
    assert t3[0].misses == 0

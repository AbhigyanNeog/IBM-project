"""
Tests for Local Anomaly Rules and Region of Interest (ROI) filtering in Module 2.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from detector import Detection
from rules import LocalRuleEngine, NormalizedRect, SourceRuleConfig


def test_restricted_zone_entry():
    config = SourceRuleConfig(
        source_id="test-cam",
        restricted_zones={"vault": NormalizedRect(0.2, 0.2, 0.6, 0.6)},
        track_dwell_limit_frames=5,
    )
    engine = LocalRuleEngine(config)

    # Detection outside restricted zone
    det_outside = Detection(class_name="bottle", confidence=0.9, x=0.05, y=0.05, width=0.1, height=0.1)
    cond1 = engine.evaluate(det_outside, "tr-1", frame_seq=1)
    assert cond1 is None

    # Detection inside restricted zone
    det_inside = Detection(class_name="bottle", confidence=0.9, x=0.3, y=0.3, width=0.1, height=0.1)
    cond2 = engine.evaluate(det_inside, "tr-1", frame_seq=2)
    assert cond2 == "restricted_zone_entry:vault"


def test_zone_dwell_limit_trigger():
    config = SourceRuleConfig(
        source_id="test-cam",
        restricted_zones={"vault": NormalizedRect(0.2, 0.2, 0.6, 0.6)},
        track_dwell_limit_frames=3,
    )
    engine = LocalRuleEngine(config)
    det = Detection(class_name="bottle", confidence=0.9, x=0.3, y=0.3, width=0.1, height=0.1)

    # Frame 1: initial entry
    c1 = engine.evaluate(det, "tr-1", frame_seq=1)
    assert c1 == "restricted_zone_entry:vault"

    # Frame 2: still inside
    c2 = engine.evaluate(det, "tr-1", frame_seq=2)
    assert c2 == "restricted_zone_entry:vault"

    # Frame 3: reaches dwell limit (3 frames)
    c3 = engine.evaluate(det, "tr-1", frame_seq=3)
    assert c3 == "zone_dwell_exceeded:vault"


def test_missing_expected_object_alert():
    config = SourceRuleConfig(
        source_id="test-cam",
        expected_classes={"box", "bottle"},
    )
    engine = LocalRuleEngine(config)

    # Frame 1: both present
    missing1 = engine.check_missing_expected_objects({"box", "bottle"}, frame_seq=1)
    assert missing1 == []

    # Frame 40: box is missing for > 30 frames
    missing2 = engine.check_missing_expected_objects({"bottle"}, frame_seq=40, max_missing_frames=30)
    assert "missing_expected_object:box" in missing2

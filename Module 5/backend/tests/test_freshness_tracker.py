"""Unit tests for FreshnessTracker without invented operational data."""

from app.freshness.tracker import FreshnessLevel, FreshnessTracker


def test_freshness_level_transitions() -> None:
    # 5.0s degraded threshold, 15.0s offline threshold
    tracker = FreshnessTracker(degraded_threshold_seconds=5.0, offline_threshold_seconds=15.0)

    now = "2026-10-30T10:00:30Z"

    # 2 seconds old -> FRESH
    t_fresh = "2026-10-30T10:00:28Z"
    assert tracker.evaluate(t_fresh, now) == FreshnessLevel.FRESH

    # 8 seconds old -> DEGRADED (5s < age <= 15s)
    t_degraded = "2026-10-30T10:00:22Z"
    assert tracker.evaluate(t_degraded, now) == FreshnessLevel.DEGRADED

    # 20 seconds old -> STALE (age > 15s)
    t_stale = "2026-10-30T10:00:10Z"
    assert tracker.evaluate(t_stale, now) == FreshnessLevel.STALE


def test_invalid_and_missing_timestamps() -> None:
    tracker = FreshnessTracker()
    assert tracker.evaluate(None) == FreshnessLevel.UNKNOWN
    assert tracker.evaluate("") == FreshnessLevel.UNKNOWN
    assert tracker.evaluate("not-a-timestamp") == FreshnessLevel.UNKNOWN


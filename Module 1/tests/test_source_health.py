from module1.source_health import build_source_health, check_source_health


def test_source_health_happy_path():
    health = build_source_health("cam-1", state="active", frame_rate=2.0, time_offset_ms=12.0, drop_count=0)
    assert health.state == "active"
    assert health.is_healthy is True


def test_source_health_missing_path():
    health = check_source_health({"source_id": "cam-1"})
    assert health.state == "error"
    assert health.is_healthy is False

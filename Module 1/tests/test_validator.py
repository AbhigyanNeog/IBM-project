from module1.validator import validate_registry_payload, validate_source


def test_validate_source_valid():
    payload = {"source_id": "cam-1", "name": "Front Camera", "path": "/tmp/front.mp4"}
    assert validate_source(payload) is True


def test_validate_source_invalid():
    payload = {"name": "Front Camera", "path": "/tmp/front.mp4"}
    assert validate_source(payload) is False


def test_validate_registry_payload_valid():
    payload = {
        "source_id": "replay-01",
        "type": "replay",
        "owner": "module1",
        "permitted_purpose": "local replay",
        "expected_location": "local-test-lab",
        "enabled": True,
        "retention": "test-only",
    }
    assert validate_registry_payload(payload).source_id == "replay-01"

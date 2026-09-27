from module1.source_registry import SourceRegistry


def test_registry_register_and_get():
    registry = SourceRegistry(path="data/test_registry.json")
    registry._sources.clear()

    source = {
        "source_id": "cam-1",
        "type": "camera",
        "owner": "module1",
        "permitted_purpose": "local test",
        "expected_location": "lab",
        "enabled": True,
        "retention": "test-only",
    }

    registered = registry.register(source)

    assert registry.get("cam-1") == registered
    assert len(registry.list()) == 1

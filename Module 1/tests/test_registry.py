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


def test_registry_enable_disable_remove():
    registry = SourceRegistry(path="data/test_registry_ops.json")
    registry._sources.clear()

    source = {
        "source_id": "phone-cam-01",
        "type": "camera",
        "owner": "module1",
        "permitted_purpose": "mobile test",
        "expected_location": "lab",
        "enabled": True,
        "retention": "test-only",
    }
    registered = registry.register(source)
    assert registered.enabled is True

    registry.disable("phone-cam-01")
    assert registry.get("phone-cam-01").enabled is False

    registry.enable("phone-cam-01")
    assert registry.get("phone-cam-01").enabled is True

    removed = registry.remove("phone-cam-01")
    assert removed is True
    assert registry.get("phone-cam-01") is None
    assert registry.remove("non-existent") is False

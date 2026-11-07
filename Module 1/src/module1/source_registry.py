from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import REGISTRY_PATH
from .schemas import SourceEntry, SourceRecord
from .validator import validate_registry_payload


class SourceRegistry:
    def __init__(self, path: str | Path = REGISTRY_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._sources: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._sources = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            self._sources = {}
            return
        if isinstance(raw, list):
            entries = raw
        elif isinstance(raw, dict):
            entries = raw.get("sources", [])
        else:
            entries = []
        for entry in entries:
            validated = validate_registry_payload(entry)
            self._sources[validated.source_id] = validated

    def persist(self) -> None:
        values = []
        for value in self._sources.values():
            if hasattr(value, "model_dump"):
                values.append(value.model_dump())
            else:
                values.append(value)
        self.path.write_text(json.dumps(values, indent=2), encoding="utf-8")

    def register(self, source: dict[str, Any] | SourceRecord | SourceEntry) -> SourceEntry | SourceRecord:
        if isinstance(source, SourceRecord):
            validated = SourceEntry(
                source_id=source.source_id,
                type="camera",
                owner="module1",
                permitted_purpose="legacy compatibility",
                expected_location="local-test-lab",
                enabled=source.enabled,
                retention="test-only",
            )
        elif isinstance(source, SourceEntry):
            validated = source
        else:
            validated = validate_registry_payload(source)
        source_id = validated.source_id
        if source_id in self._sources:
            raise ValueError(f"Source {source_id} already exists.")
        self._sources[source_id] = validated
        self.persist()
        return validated

    def get(self, source_id: str) -> Any | None:
        return self._sources.get(source_id)

    def list(self) -> list[Any]:
        return list(self._sources.values())

    def enable(self, source_id: str) -> Any:
        source = self.get(source_id)
        if source is None:
            raise KeyError(f"Unknown source: {source_id}")
        source.enabled = True
        self.persist()
        return source

    def disable(self, source_id: str) -> Any:
        source = self.get(source_id)
        if source is None:
            raise KeyError(f"Unknown source: {source_id}")
        source.enabled = False
        self.persist()
        return source

    def remove(self, source_id: str) -> bool:
        if source_id in self._sources:
            del self._sources[source_id]
            self.persist()
            return True
        return False

    def create_default_source(self) -> SourceEntry:
        default_sources = [
            {
                "source_id": "laptop-webcam-01",
                "type": "camera",
                "owner": "module1",
                "permitted_purpose": "laptop built-in camera live acquisition",
                "expected_location": "local-workstation",
                "enabled": True,
                "retention": "test-only",
            },
            {
                "source_id": "phone-cam-01",
                "type": "camera",
                "owner": "module1",
                "permitted_purpose": "primary smartphone camera live acquisition",
                "expected_location": "field-mobile-01",
                "enabled": True,
                "retention": "test-only",
            },
            {
                "source_id": "phone-cam-02",
                "type": "camera",
                "owner": "module1",
                "permitted_purpose": "secondary smartphone camera live acquisition",
                "expected_location": "field-mobile-02",
                "enabled": True,
                "retention": "test-only",
            },
            {
                "source_id": "replay-lab-01",
                "type": "replay",
                "owner": "module1",
                "permitted_purpose": "controlled Module 1 replay testing",
                "expected_location": "local-test-lab",
                "enabled": True,
                "retention": "test-only",
            },
        ]
        first_entry = None
        for src in default_sources:
            if src["source_id"] not in self._sources:
                entry = self.register(src)
                if first_entry is None:
                    first_entry = entry
            elif first_entry is None:
                first_entry = self._sources[src["source_id"]]
        return first_entry or self._sources.get("replay-lab-01")

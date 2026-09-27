from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path

from .config import EVENTS_PATH, HEALTH_PATH
from .schemas import SourceFrame, SourceHealth


class Publisher(ABC):
    @abstractmethod
    def publish_source_frame(self, frame: SourceFrame) -> None:
        raise NotImplementedError

    @abstractmethod
    def publish_source_health(self, health: SourceHealth) -> None:
        raise NotImplementedError


class LocalPublisher(Publisher):
    def __init__(self, events_path: Path | str = EVENTS_PATH, health_path: Path | str = HEALTH_PATH) -> None:
        self.events_path = Path(events_path)
        self.health_path = Path(health_path)
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        self.health_path.parent.mkdir(parents=True, exist_ok=True)

    def publish_source_frame(self, frame: SourceFrame) -> None:
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(frame.model_dump(mode="json"), separators=(",", ":")) + "\n")

    def publish_source_health(self, health: SourceHealth) -> None:
        with self.health_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(health.model_dump(mode="json"), separators=(",", ":")) + "\n")

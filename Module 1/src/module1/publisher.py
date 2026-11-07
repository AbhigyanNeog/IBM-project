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


def _detect_nats_url(explicit_url: str | None = None) -> str:
    if explicit_url:
        return explicit_url
    import os
    env_url = os.environ.get("MODULE6_NATS_URL") or os.environ.get("NATS_URL")
    if env_url:
        return env_url
    import socket
    try:
        with socket.create_connection(("nats", 4222), timeout=0.2):
            return "nats://nats:4222"
    except Exception:
        pass
    try:
        with socket.create_connection(("127.0.0.1", 4222), timeout=0.2):
            return "nats://127.0.0.1:4222"
    except Exception:
        pass
    return ""


class RealtimePublisher(LocalPublisher):
    """Hybrid publisher that always appends to local JSONL (guaranteeing zero data loss
    for replay and offline testing) and asynchronously publishes to NATS JetStream when active."""

    def __init__(
        self,
        events_path: Path | str = EVENTS_PATH,
        health_path: Path | str = HEALTH_PATH,
        nats_url: str | None = None,
    ) -> None:
        super().__init__(events_path=events_path, health_path=health_path)
        self.nats_url = _detect_nats_url(nats_url)
        self._nc = None
        self._js = None
        self._loop = None

    def _ensure_async_publish(self, subject: str, payload_dict: dict) -> None:
        if not self.nats_url:
            return
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._publish_nats(subject, payload_dict))
        except RuntimeError:
            pass

    async def _publish_nats(self, subject: str, payload_dict: dict) -> None:
        try:
            import nats
            if self._nc is None or self._nc.is_closed:
                self._nc = await nats.connect(self.nats_url, connect_timeout=1.5, max_reconnect_attempts=2)
                self._js = self._nc.jetstream()
            data = json.dumps(payload_dict).encode("utf-8")
            if self._js:
                await self._js.publish(subject, data)
            elif self._nc:
                await self._nc.publish(subject, data)
        except Exception:
            # Gracefully handle NATS unavailability without failing ingestion
            pass

    def publish_source_frame(self, frame: SourceFrame) -> None:
        super().publish_source_frame(frame)
        self._ensure_async_publish("hev.v1.source.frame", frame.model_dump(mode="json"))

    def publish_source_health(self, health: SourceHealth) -> None:
        super().publish_source_health(health)
        payload = health.model_dump(mode="json")
        if payload.get("reason") is None:
            payload["reason"] = ""
        self._ensure_async_publish("hev.v1.source.health", payload)


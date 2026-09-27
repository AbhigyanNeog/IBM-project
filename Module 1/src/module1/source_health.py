from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from .schemas import SourceHealth


def build_source_health(
    source_id: str,
    *,
    state: str = "active",
    frame_rate: float = 0.0,
    time_offset_ms: float = 0.0,
    drop_count: int = 0,
    reason: str | None = None,
) -> SourceHealth:
    return SourceHealth(
        event_id=uuid4(),
        source_id=source_id,
        state=state,
        last_seen=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        frame_rate=float(frame_rate),
        time_offset_ms=float(time_offset_ms),
        drop_count=int(drop_count),
        reason=reason,
    )


def check_source_health(source: dict) -> SourceHealth:
    source_id = str(source.get("source_id", "unknown"))
    if not source:
        return build_source_health(source_id, state="error", reason="Empty source payload", drop_count=1)
    if not source.get("path"):
        return build_source_health(source_id, state="error", reason="Path is missing", drop_count=1)
    return build_source_health(source_id, state="active", reason=None)

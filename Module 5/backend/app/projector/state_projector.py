"""Server-Side State Projector.

Maintains the authoritative in-memory current state, increments a strictly
monotonic stream_version on every committed update, calculates deterministic state
hashes, and generates ordered deltas for connected clients.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from ..models.internal_state import (
    EntityRecord,
    EntityStatus,
    OperationalAlert,
    OperationalRecommendation,
    StateDelta,
    StateOperation,
    StateSnapshot,
)


def _compute_sha256(data: Any) -> str:
    """Computes a canonical SHA-256 hash for JSON-serializable data."""
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


class StateProjector:
    """Deterministic server-side projection engine."""

    def __init__(self, operational_mode: str = "offline") -> None:
        self._operational_mode = operational_mode
        self._stream_version: int = 0
        self._entities: Dict[str, EntityRecord] = {}
        self._alerts: Dict[str, OperationalAlert] = {}
        self._recommendations: Dict[str, OperationalRecommendation] = {}
        self._delta_history: List[StateDelta] = []
        self._max_history: int = 500

    @property
    def stream_version(self) -> int:
        """Current monotonic committed stream version."""
        return self._stream_version

    def apply_delta(self, delta: StateDelta) -> StateDelta:
        """Applies a pre-formed StateDelta, advancing the stream version."""
        from_ver = self._stream_version
        to_ver = from_ver + 1

        # Re-tag delta with the exact committed stream versions
        committed_delta = StateDelta(
            delta_id=delta.delta_id or str(uuid.uuid4()),
            from_version=from_ver,
            to_version=to_ver,
            entity_type=delta.entity_type,
            entity_id=delta.entity_id,
            operation=delta.operation,
            timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            payload_hash=delta.payload_hash or _compute_sha256(delta.payload),
            payload=delta.payload,
        )

        if delta.entity_type == "entity":
            if delta.operation == StateOperation.UPSERT:
                self._entities[delta.entity_id] = EntityRecord(**delta.payload)
            elif delta.operation == StateOperation.DELETE:
                self._entities.pop(delta.entity_id, None)
            elif delta.operation == StateOperation.STATUS_UPDATE:
                if delta.entity_id in self._entities:
                    current = self._entities[delta.entity_id]
                    updated = current.model_copy(update={"status": delta.payload.get("status", current.status)})
                    self._entities[delta.entity_id] = updated

        elif delta.entity_type == "alert":
            if delta.operation == StateOperation.UPSERT:
                self._alerts[delta.entity_id] = OperationalAlert(**delta.payload)
            elif delta.operation == StateOperation.DELETE:
                self._alerts.pop(delta.entity_id, None)

        elif delta.entity_type == "recommendation":
            if delta.operation == StateOperation.UPSERT:
                self._recommendations[delta.entity_id] = OperationalRecommendation(**delta.payload)
            elif delta.operation == StateOperation.DELETE:
                self._recommendations.pop(delta.entity_id, None)
            elif delta.operation == StateOperation.STATUS_UPDATE:
                if delta.entity_id in self._recommendations:
                    rec = self._recommendations[delta.entity_id]
                    updated_rec = rec.model_copy(update={"status": delta.payload.get("status", rec.status)})
                    self._recommendations[delta.entity_id] = updated_rec

        self._stream_version = to_ver
        self._delta_history.append(committed_delta)
        if len(self._delta_history) > self._max_history:
            self._delta_history.pop(0)

        return committed_delta

    def get_snapshot(self) -> StateSnapshot:
        """Returns the complete, point-in-time committed state snapshot."""
        entities_dict = {k: v.model_dump() for k, v in self._entities.items()}
        alerts_dict = {k: v.model_dump() for k, v in self._alerts.items()}
        recs_dict = {k: v.model_dump() for k, v in self._recommendations.items()}

        state_payload = {
            "version": self._stream_version,
            "entities": entities_dict,
            "alerts": alerts_dict,
            "recommendations": recs_dict,
        }
        state_hash = _compute_sha256(state_payload)

        return StateSnapshot(
            stream_version=self._stream_version,
            timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            operational_mode=self._operational_mode,
            entities=self._entities,
            alerts=self._alerts,
            recommendations=self._recommendations,
            state_hash=state_hash,
        )

    def get_deltas_since(self, since_version: int) -> Optional[List[StateDelta]]:
        """Returns deltas from a given version to the current version.
        
        Returns None if since_version is too old (purged from history),
        indicating that a full snapshot resync is required.
        """
        if since_version == self._stream_version:
            return []
        if since_version > self._stream_version:
            return None  # Client version is ahead of server; invalid state

        # Check if the oldest delta in history matches or precedes since_version
        if not self._delta_history:
            return [] if since_version == 0 else None

        oldest_available = self._delta_history[0].from_version
        if since_version < oldest_available:
            return None  # Version gap exceeds buffered history -> force snapshot

        deltas = [d for d in self._delta_history if d.from_version >= since_version]
        return deltas


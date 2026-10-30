"""Unit tests for WebSocket ConnectionManager.

Tests verify server-tracked versions, ordered delta emissions, and version gap detection.
"""

import json
from unittest.mock import AsyncMock
import pytest
from app.models.internal_state import StateDelta, StateOperation
from app.projector.state_projector import StateProjector
from app.ws.connection_manager import ConnectionManager


class MockWebSocket:
    """Mock WebSocket for testing connection manager interactions."""

    def __init__(self) -> None:
        self.accept = AsyncMock()
        self.send_text = AsyncMock()
        self.sent_messages: list[dict] = []

        async def record_send(text: str) -> None:
            self.sent_messages.append(json.loads(text))

        self.send_text.side_effect = record_send


@pytest.mark.asyncio
async def test_client_connect_synchronized() -> None:
    projector = StateProjector()
    manager = ConnectionManager(projector=projector)
    ws = MockWebSocket()

    session = await manager.register(ws, declared_client_version=0)
    assert manager.active_client_count == 1
    assert session.last_acked_version == 0
    assert len(ws.sent_messages) == 1
    assert ws.sent_messages[0]["type"] == "SYNC_STATUS"
    assert ws.sent_messages[0]["status"] == "SYNCHRONIZED"


@pytest.mark.asyncio
async def test_client_connect_with_available_deltas() -> None:
    projector = StateProjector()
    projector.apply_delta(
        StateDelta(
            delta_id="d1",
            from_version=0,
            to_version=1,
            entity_type="generic",
            entity_id="e1",
            operation=StateOperation.UPSERT,
            timestamp="2026-10-30T10:00:00Z",
            payload_hash="sha256:1",
            payload={},
        )
    )
    manager = ConnectionManager(projector=projector)
    ws = MockWebSocket()

    # Client is at version 0, server is at 1
    session = await manager.register(ws, declared_client_version=0)
    assert session.last_acked_version == 1
    assert len(ws.sent_messages) == 1
    assert ws.sent_messages[0]["type"] == "ORDERED_DELTA"
    assert ws.sent_messages[0]["delta"]["from_version"] == 0
    assert ws.sent_messages[0]["delta"]["to_version"] == 1


@pytest.mark.asyncio
async def test_server_detected_version_gap_triggers_resync() -> None:
    projector = StateProjector()
    manager = ConnectionManager(projector=projector)
    ws = MockWebSocket()

    # Client registered at version 0
    session = await manager.register(ws, declared_client_version=0)
    ws.sent_messages.clear()

    # Server receives delta from 5 -> 6 (client was at 0, creating a massive gap)
    gap_delta = StateDelta(
        delta_id="d-gap",
        from_version=5,
        to_version=6,
        entity_type="generic",
        entity_id="e-gap",
        operation=StateOperation.UPSERT,
        timestamp="2026-10-30T10:00:05Z",
        payload_hash="sha256:gap",
        payload={},
    )

    await manager.broadcast_delta(gap_delta)
    assert len(ws.sent_messages) == 1
    assert ws.sent_messages[0]["type"] == "SNAPSHOT_REQUIRED"
    assert ws.sent_messages[0]["reason"] == "SERVER_DETECTED_GAP"
    assert session.is_resyncing is True


"""WebSocket Connection Manager.

Maintains server-tracked client versions, broadcasts ordered deltas, detects
version gaps, and enforces snapshot resynchronization.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional
from fastapi import WebSocket
from ..models.internal_state import StateDelta
from ..projector.state_projector import StateProjector

logger = logging.getLogger(__name__)


@dataclass
class ClientSession:
    """Server-side record of a connected client's synchronization state."""
    client_id: str
    websocket: WebSocket
    last_acked_version: int
    connected_at: str
    is_resyncing: bool = False


class ConnectionManager:
    """Manages active WebSocket sessions and ensures ordered state delivery."""

    def __init__(self, projector: StateProjector) -> None:
        self.projector = projector
        self._active_sessions: Dict[str, ClientSession] = {}
        self._lock = asyncio.Lock()

    @property
    def active_client_count(self) -> int:
        return len(self._active_sessions)

    async def register(self, websocket: WebSocket, declared_client_version: int = 0) -> ClientSession:
        """Accepts a WebSocket connection and verifies the client's version against the server."""
        await websocket.accept()
        client_id = str(uuid.uuid4())

        session = ClientSession(
            client_id=client_id,
            websocket=websocket,
            last_acked_version=declared_client_version,
            connected_at="",
        )

        async with self._lock:
            self._active_sessions[client_id] = session

        current_ver = self.projector.stream_version

        # Evaluate if client needs initial snapshot or delta catch-up
        if declared_client_version == current_ver:
            # Client is already fully synchronized
            await self._send_json(session, {
                "type": "SYNC_STATUS",
                "status": "SYNCHRONIZED",
                "server_version": current_ver,
                "client_id": client_id,
            })
        else:
            # Attempt delta catch-up if available in server buffer
            missed_deltas = self.projector.get_deltas_since(declared_client_version)
            if missed_deltas is not None and len(missed_deltas) > 0:
                for delta in missed_deltas:
                    await self._send_json(session, {
                        "type": "ORDERED_DELTA",
                        "delta": delta.model_dump(),
                    })
                    session.last_acked_version = delta.to_version
            else:
                # Gap is too wide or cold start -> signal snapshot recovery
                session.is_resyncing = True
                await self._send_json(session, {
                    "type": "SNAPSHOT_REQUIRED",
                    "reason": "VERSION_GAP_OR_INITIAL",
                    "server_version": current_ver,
                    "client_id": client_id,
                })

        return session

    async def unregister(self, client_id: str) -> None:
        """Removes a disconnected client session."""
        async with self._lock:
            self._active_sessions.pop(client_id, None)

    async def handle_client_ack(self, client_id: str, acked_version: int) -> None:
        """Updates the server-maintained version acknowledgment for a client."""
        async with self._lock:
            session = self._active_sessions.get(client_id)
            if not session:
                return

            current_ver = self.projector.stream_version
            session.last_acked_version = acked_version

            if session.is_resyncing and acked_version == current_ver:
                session.is_resyncing = False

    async def broadcast_delta(self, delta: StateDelta) -> None:
        """Broadcasts an ordered delta to all active clients and detects gaps."""
        async with self._lock:
            disconnected_ids: List[str] = []

            for client_id, session in self._active_sessions.items():
                try:
                    # Verify if this delta is the direct successor for the client
                    if session.last_acked_version == delta.from_version:
                        await self._send_json(session, {
                            "type": "ORDERED_DELTA",
                            "delta": delta.model_dump(),
                        })
                        session.last_acked_version = delta.to_version
                    else:
                        # Version gap detected on server side! Force snapshot resynchronization
                        session.is_resyncing = True
                        await self._send_json(session, {
                            "type": "SNAPSHOT_REQUIRED",
                            "reason": "SERVER_DETECTED_GAP",
                            "server_version": self.projector.stream_version,
                            "expected_version": delta.from_version,
                            "client_version": session.last_acked_version,
                        })
                except Exception as exc:
                    logger.warning("Failed to send delta to client %s: %s", client_id, exc)
                    disconnected_ids.append(client_id)

            for cid in disconnected_ids:
                self._active_sessions.pop(cid, None)

    async def _send_json(self, session: ClientSession, payload: dict) -> None:
        """Safely serializes and sends a JSON payload to a client."""
        text = json.dumps(payload)
        await session.websocket.send_text(text)


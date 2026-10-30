"""Health check and service status REST endpoint."""

from datetime import datetime, timezone
from typing import Any, Dict
from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/v1", tags=["Health"])


@router.get("/health")
async def get_health(request: Request) -> Dict[str, Any]:
    """Returns Module 5 service health and current stream version."""
    projector = request.app.state.projector
    ws_manager = request.app.state.ws_manager
    config = request.app.state.config

    return {
        "service": "module5-shared-operational-picture",
        "status": "HEALTHY",
        "version": "1.0.0-phase1",
        "stream_version": projector.stream_version,
        "active_clients": ws_manager.active_client_count,
        "operational_mode": config.OPERATIONAL_MODE,
        "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "integrations": {
            "nats_bus": "INACTIVE (Pending Contract Verification)",
            "approval_publishing": "LOCKED (Pending Authorization Contract)",
            "map_profile": config.OPERATIONAL_MODE,
        },
    }


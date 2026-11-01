"""REST routes for upstream module integration status and triggers."""

from typing import Any, Dict
from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/v1/integrations", tags=["Integrations"])


@router.get("/status")
async def get_integrations_status(request: Request) -> Dict[str, Any]:
    """Returns the current connectivity, paths, and ingestion telemetry for Modules 1-4."""
    collector = getattr(request.app.state, "collector", None)
    if collector:
        return collector.status_summary
    return {
        "status": "NOT_CONFIGURED",
        "modules": {},
        "total_entities": 0,
        "total_alerts": 0,
        "total_recommendations": 0,
    }


@router.post("/poll")
async def trigger_upstream_poll(request: Request) -> Dict[str, Any]:
    """Triggers an immediate collection run across upstream Modules 1, 2, 3, and 4."""
    collector = getattr(request.app.state, "collector", None)
    if not collector:
        return {"error": "UpstreamCollector not initialized"}
    summary = await collector.collect_all()
    return {
        "status": "SUCCESS",
        "summary": summary,
    }


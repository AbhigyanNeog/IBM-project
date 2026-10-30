"""Snapshot and catch-up REST endpoint."""

from fastapi import APIRouter, Depends, Request
from ..models.internal_state import StateSnapshot
from ..projector.state_projector import StateProjector

router = APIRouter(prefix="/api/v1/state", tags=["State"])


def get_projector(request: Request) -> StateProjector:
    """Dependency provider for StateProjector singleton."""
    return request.app.state.projector


@router.get("/snapshot", response_model=StateSnapshot)
async def get_state_snapshot(
    projector: StateProjector = Depends(get_projector),
) -> StateSnapshot:
    """Returns the point-in-time committed state snapshot.
    
    Used by clients for initial hydration, offline catch-up, and gap recovery.
    """
    return projector.get_snapshot()


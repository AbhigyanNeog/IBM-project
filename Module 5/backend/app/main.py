"""FastAPI Application Entrypoint for Module 5.

Provides the REST API for snapshots, service health, and the WebSocket endpoint
for real-time, ordered state delta synchronization.
"""

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncGenerator
import json
import logging
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .projector.state_projector import StateProjector
from .ws.connection_manager import ConnectionManager
from .api.routes_snapshot import router as snapshot_router
from .api.routes_health import router as health_router
from .api.routes_integrations import router as integrations_router
from .integrations.upstream_collector import UpstreamCollector

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("module5")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Lifespan context manager initializing core projection and sync engines."""
    logger.info("Initializing Module 5 State Projection Service...")
    logger.info(
        "Module 5 active. Mode: %s, Bound: %s:%d",
        app.state.config.OPERATIONAL_MODE,
        app.state.config.HOST,
        app.state.config.PORT,
    )

    # Background periodic upstream collector loop to keep operational picture fresh
    async def _poll_loop():
        try:
            await app.state.collector.collect_all()
        except Exception as e:
            logger.warning("Initial upstream collection error: %s", e)

        interval = getattr(app.state.config, "UPSTREAM_POLL_INTERVAL_SECONDS", 5.0)
        while True:
            try:
                await asyncio.sleep(interval)
                await app.state.collector.collect_all()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Periodic upstream collection error: %s", e)

    poll_task = asyncio.create_task(_poll_loop())
    yield
    poll_task.cancel()
    try:
        await poll_task
    except asyncio.CancelledError:
        pass
    logger.info("Shutting down Module 5 State Projection Service...")


def create_app() -> FastAPI:
    """Factory function creating the configured FastAPI instance."""
    app = FastAPI(
        title="Module 5: Shared Operational Picture & Operator Interface API",
        version="1.0.0-phase1",
        description="Authoritative state projection, snapshot synchronization, and real-time delta distribution.",
        lifespan=lifespan,
    )

    # Initialize state engines
    projector = StateProjector(operational_mode=settings.OPERATIONAL_MODE)
    ws_manager = ConnectionManager(projector=projector)
    collector = UpstreamCollector(projector=projector, ws_manager=ws_manager, config=settings)

    app.state.projector = projector
    app.state.ws_manager = ws_manager
    app.state.collector = collector
    app.state.config = settings

    # Configure CORS strictly
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # Mount REST endpoints
    app.include_router(snapshot_router)
    app.include_router(health_router)
    app.include_router(integrations_router)

    # Standard /health alias for container and orchestrator probes
    @app.get("/health", tags=["Health"])
    async def get_root_health(request: Request):
        from .api.routes_health import get_health
        return await get_health(request)

    # Mount WebSocket endpoint
    @app.websocket("/ws/updates")
    async def websocket_updates(
        websocket: WebSocket,
        client_version: int = Query(0, description="Last committed stream_version acknowledged by client"),
    ) -> None:
        mgr: ConnectionManager = app.state.ws_manager
        session = await mgr.register(websocket, declared_client_version=client_version)
        try:
            while True:
                data_text = await websocket.receive_text()
                try:
                    msg = json.loads(data_text)
                    msg_type = msg.get("type")
                    if msg_type == "ACK":
                        acked_ver = int(msg.get("version", session.last_acked_version))
                        await mgr.handle_client_ack(session.client_id, acked_ver)
                    elif msg_type == "PING":
                        await websocket.send_text(json.dumps({"type": "PONG"}))
                except json.JSONDecodeError:
                    pass
        except WebSocketDisconnect:
            await mgr.unregister(session.client_id)
        except Exception as exc:
            logger.warning("WebSocket exception for client %s: %s", session.client_id, exc)
            await mgr.unregister(session.client_id)

    return app


app = create_app()

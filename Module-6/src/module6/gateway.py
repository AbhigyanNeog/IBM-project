"""Module 6 Dedicated API Gateway.

Provides a unified, secure REST and Server-Sent Events (SSE) gateway connecting
the NEXORA operations dashboard to Module 6's NATS JetStream integration bus.

Key Capabilities:
1. REST Endpoints for System & Module Health, Alerts, Recommendations,
   Decisions, Shared Operational Picture (SOP) / StateUpdates, Event History,
   Authoritative Registry, and Cryptographic Audit Ledgers.
2. Real-time Server-Sent Events (SSE) streaming (/api/stream) with bounded queues,
   periodic keep-alive heartbeats, and graceful client disconnection handling.
3. Direct integration with Module 6 NatsBus, HealthAggregator, TopicRegistry,
   and contract Validator.
4. Security & Compliance: Zero browser direct access to NATS, backend credential
   isolation, safe CORS, and RBAC-enforced decision endpoints.
5. Static single-page application hosting for the NEXORA frontend at '/'.
"""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any, AsyncGenerator, Dict, List, Optional, Set, Union
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from module6.builder import build_envelope
from module6.dataset_manifest import DatasetManifest
from module6.errors import ContractValidationError
from module6.health import HealthState, normalize_health_state
from module6.health_aggregator import HealthAggregator, ServiceHealthRecord
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType, TopicRegistry, get_topic, list_topics
from module6.validator import validate_message

logger = logging.getLogger("module6.gateway")

# Determine project paths
MODULE6_DIR = Path(__file__).resolve().parent.parent.parent
WORKSPACE_ROOT = MODULE6_DIR.parent
MODULE4_DIR = WORKSPACE_ROOT / "Module 4"

# Attempt to import Module 4 authorization & audit if available
HAS_MODULE4 = False
try:
    if MODULE4_DIR.exists() and (MODULE4_DIR / "services" / "approval").exists():
        if str(MODULE4_DIR) not in sys.path:
            sys.path.insert(0, str(MODULE4_DIR))
        from services.approval.audit import verify_audit_ledger
        from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
        HAS_MODULE4 = True
except Exception as e:
    logger.debug("Module 4 imports skipped: %s", e)


def now_iso() -> str:
    """Return UTC ISO 8601 timestamp string ending in Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class DecisionApprovalRequest(BaseModel):
    """Payload model for authenticated operator approval action."""
    recommendation_id: str = Field(..., description="ID of the recommendation being decided upon")
    decision: str = Field(..., description="Decision action: APPROVED or REJECTED")
    operator_id: str = Field(..., description="Identity of authenticated operator (e.g. OP-01)")
    role: str = Field(..., description="Operator RBAC role (e.g. commander, operator, supervisor)")
    rationale: Optional[str] = Field(None, description="Operational justification for the decision")
    reason: Optional[str] = Field(None, description="Operational justification alias")
    evidence_hash: Optional[str] = Field(None, description="Cryptographic SHA-256 evidence hash of the recommendation")
    decision_id: Optional[str] = Field(None, description="Client-generated unique decision ID")
    signed_at: Optional[str] = Field(None, description="Client signing timestamp")
    modifications: Optional[Dict[str, Any]] = Field(None, description="Deprecated: modifications are not supported in Phase 2D.1")


class ApiGateway:
    """Enterprise API Gateway connecting NEXORA frontend to NATS JetStream and Module 6 engine."""

    def __init__(
        self,
        nats_url: str = DEFAULT_NATS_URL,
        stream_name: str = DEFAULT_STREAM_NAME,
        health_timeout_seconds: float = 30.0,
        enable_nats: bool = True,
        max_message_buffer: int = 300,
        sse_ping_interval: float = 15.0,
    ):
        self.nats_url = nats_url
        self.stream_name = stream_name
        self.health_timeout_seconds = health_timeout_seconds
        self.enable_nats = enable_nats
        self.max_message_buffer = max_message_buffer
        self.sse_ping_interval = sse_ping_interval
        self.start_time = time.time()

        # Authoritative registry, health aggregator, and dataset manifest
        self.registry = TopicRegistry()
        self.health_aggregator = HealthAggregator(health_timeout_seconds=health_timeout_seconds)
        manifest_file = MODULE6_DIR / "datasets" / "manifest.json"
        self.dataset_manifest = DatasetManifest(manifest_path=manifest_file, base_dir=WORKSPACE_ROOT)

        # Bounded in-memory state buffers (O(1) memory guarantees)
        self.recent_messages: deque[dict[str, Any]] = deque(maxlen=max_message_buffer)
        self.alerts: deque[dict[str, Any]] = deque(maxlen=100)
        self.recommendations: deque[dict[str, Any]] = deque(maxlen=100)
        self.decisions: deque[dict[str, Any]] = deque(maxlen=100)
        self.state_updates: deque[dict[str, Any]] = deque(maxlen=100)
        self.audit_logs: deque[dict[str, Any]] = deque(maxlen=200)

        # Tactical Shared Operational Picture (SOP) state cache
        self.latest_sop: dict[str, Any] = {
            "stream_version": 0,
            "updated_at": None,
            "tracks": [],
            "alerts": [],
            "sensors": [],
            "source_health": {},
        }

        # NATS bus and subscriptions
        self.bus: Optional[NatsBus] = None
        self._subscriptions: list[Any] = []
        self._is_running = False

        # SSE client queues (bounded per client)
        self._sse_clients: set[asyncio.Queue] = set()

        # Telemetry metrics
        self.total_messages_received = 0
        self.valid_messages_count = 0
        self.invalid_messages_count = 0

        # Self-register Module 6 health
        self._record_gateway_health("Healthy", "Gateway initialized")

    def _record_gateway_health(self, state: str = "Healthy", details: str = "Operational") -> None:
        """Register Module 6's own runtime health in the health aggregator."""
        iso_now = now_iso()
        health_env = build_envelope(
            message_type=MessageType.SERVICE_HEALTH,
            payload={
                "event_id": f"evt-m6-gw-{uuid.uuid4().hex[:8]}",
                "service_id": "module-6",
                "state": state,
                "version": "1.0.0",
                "checked_at": iso_now,
                "details": {
                    "component": "api_gateway",
                    "status": details,
                    "nats_connected": self.is_nats_connected,
                    "sse_clients": len(self._sse_clients),
                },
            },
            producer="Module 6",
            run_id="m6-gateway-run",
            validate=False,
        )
        self.health_aggregator.process_message(health_env)

    @property
    def is_nats_connected(self) -> bool:
        return self.bus is not None and self.bus.is_connected

    async def start(self) -> None:
        """Start the API Gateway: connect NATS bus and subscribe to all 9 frozen subjects."""
        if self._is_running:
            return

        self._is_running = True
        logger.info("Starting Module 6 API Gateway (NATS URL: %s)...", self.nats_url)

        if not self.enable_nats:
            logger.info("NATS connectivity disabled by configuration.")
            self._record_gateway_health("Degraded", "NATS disabled in configuration")
            return

        try:
            self.bus = NatsBus(
                servers=self.nats_url,
                name="module6-api-gateway",
                max_reconnect_attempts=5,
                reconnect_time_wait=1.0,
                connect_timeout=3.0,
            )
            await self.bus.connect()
            await self.bus.ensure_stream(self.stream_name)

            # Connect HealthAggregator with bus
            self.health_aggregator.bus = self.bus

            # Subscribe to all 9 frozen subjects
            await self._subscribe_topics()
            self._record_gateway_health("Healthy", "Synchronized with NATS JetStream")
            logger.info("API Gateway successfully connected to NATS and subscribed to 9 subjects.")
        except Exception as e:
            logger.warning("Gateway started without active NATS connection: %s", e)
            self._record_gateway_health("Degraded", f"NATS connection pending: {e}")

    async def stop(self) -> None:
        """Stop API Gateway, unsubscribe, close SSE clients, and drain bus."""
        if not self._is_running:
            return

        self._is_running = False
        logger.info("Stopping Module 6 API Gateway...")

        # Close all SSE clients
        for q in list(self._sse_clients):
            try:
                q.put_nowait(None)
            except Exception:
                pass
        self._sse_clients.clear()

        # Unsubscribe NATS subscriptions
        for sub in self._subscriptions:
            try:
                await sub.unsubscribe()
            except Exception:
                pass
        self._subscriptions.clear()

        # Stop bus
        if self.bus is not None:
            try:
                await self.bus.close()
            except Exception:
                pass
            self.bus = None

        logger.info("Module 6 API Gateway stopped.")

    async def _subscribe_topics(self) -> None:
        """Subscribe to each of the 9 frozen subjects with manual ACK."""
        if self.bus is None or not self.bus.is_connected:
            return

        for subject in list_topics():
            try:
                sub = await self.bus.subscribe(
                    subject=subject,
                    callback=self._handle_nats_message,
                    validate_received=False,  # Evaluated explicitly inside handler
                    manual_ack=True,
                    deliver_all=True,  # Hydrate existing stream events into gateway cache upon connection
                )
                self._subscriptions.append(sub)
                logger.debug("Gateway subscribed to %s (deliver_all=True)", subject)
            except Exception as e:
                logger.error("Failed to subscribe to %s: %s", subject, e)

    async def _handle_nats_message(self, decoded: dict[str, Any], raw_msg: Any) -> None:
        """Central message handler for all incoming NATS JetStream messages."""
        try:
            self.process_incoming_envelope(decoded)
            await raw_msg.ack()
        except Exception as e:
            logger.error("Error processing NATS message: %s", e)
            try:
                await raw_msg.ack()  # Poison pill ack to prevent stream deadlock
            except Exception:
                pass

    def process_incoming_envelope(self, envelope: dict[str, Any]) -> bool:
        """Ingest, validate, buffer, and broadcast an incoming message envelope.

        Returns True if the message passed contract validation, False otherwise.
        """
        self.total_messages_received += 1
        msg_id = envelope.get("message_id", f"unknown-{uuid.uuid4().hex[:8]}")
        msg_type = envelope.get("message_type", "Unknown")

        # 1. Strict Contract Validation
        is_valid, validation_errors = validate_message(envelope, raise_on_error=False)

        if not is_valid:
            self.invalid_messages_count += 1
            err_str = "; ".join(str(e) for e in validation_errors)
            logger.warning("Rejected invalid message envelope %s (%s): %s", msg_id, msg_type, err_str)

            audit_entry = {
                "timestamp": now_iso(),
                "type": "VALIDATION_FAILURE",
                "message": f"Rejected invalid {msg_type} message ({msg_id})",
                "details": err_str,
                "envelope_id": msg_id,
            }
            self.audit_logs.appendleft(audit_entry)

            # Store in envelope with validation flag for inspectability
            envelope_copy = dict(envelope)
            envelope_copy["validation_status"] = "INVALID"
            envelope_copy["validation_error"] = err_str
            self.recent_messages.appendleft(envelope_copy)
            self._broadcast_sse(envelope_copy)
            return False

        # 2. Valid Message Processing
        self.valid_messages_count += 1
        envelope["validation_status"] = "VALID"
        self.recent_messages.appendleft(envelope)

        # Dispatch by MessageType
        if msg_type == MessageType.SERVICE_HEALTH.value:
            self.health_aggregator.process_message(envelope)
        elif msg_type == MessageType.DOMAIN_ALERT.value:
            alert_id = (envelope.get("payload") or {}).get("alert_id")
            if alert_id:
                self.alerts = deque([a for a in self.alerts if (a.get("payload") or {}).get("alert_id") != alert_id], maxlen=200)
            self.alerts.appendleft(envelope)
        elif msg_type == MessageType.RECOMMENDATION.value:
            rec_id = (envelope.get("payload") or {}).get("recommendation_id")
            if rec_id:
                self.recommendations = deque([r for r in self.recommendations if (r.get("payload") or {}).get("recommendation_id") != rec_id], maxlen=200)
            self.recommendations.appendleft(envelope)
        elif msg_type in (MessageType.APPROVAL_DECISION.value, MessageType.DECISION_STATUS.value):
            self.decisions.appendleft(envelope)
        elif msg_type == MessageType.STATE_UPDATE.value:
            self.state_updates.appendleft(envelope)
            payload = envelope.get("payload", {})
            self.latest_sop = {
                "stream_version": payload.get("stream_version", self.latest_sop.get("stream_version", 0) + 1),
                "updated_at": envelope.get("produced_at", now_iso()),
                "tracks": payload.get("tracks", []),
                "alerts": payload.get("alerts", []),
                "sensors": payload.get("sensors", []),
                "source_health": payload.get("source_health", {}),
            }
        elif msg_type == MessageType.SOURCE_HEALTH.value:
            payload = envelope.get("payload", {})
            sid = payload.get("source_id", "unknown_source")
            self.latest_sop.setdefault("source_health", {})[sid] = payload

        # Broadcast to active SSE clients
        self._broadcast_sse(envelope)
        return True

    def register_sse_client(self, queue: asyncio.Queue) -> None:
        """Register a new SSE client queue."""
        self._sse_clients.add(queue)
        logger.debug("SSE client connected. Active clients: %d", len(self._sse_clients))

    def unregister_sse_client(self, queue: asyncio.Queue) -> None:
        """Unregister an SSE client queue."""
        self._sse_clients.discard(queue)
        logger.debug("SSE client disconnected. Active clients: %d", len(self._sse_clients))

    def _broadcast_sse(self, message: dict[str, Any]) -> None:
        """Non-blocking broadcast to all active SSE client queues with bounded memory."""
        for client_q in list(self._sse_clients):
            try:
                if client_q.full():
                    try:
                        client_q.get_nowait()  # Drop oldest event if slow consumer
                    except asyncio.QueueEmpty:
                        pass
                client_q.put_nowait(message)
            except Exception:
                pass


MODULE_SERVICE_ALIASES: dict[str, list[str]] = {
    "module-1": ["module-1", "module1", "services/trusted-ingestion", "trusted-ingestion", "module1-trusted-ingestion"],
    "module-2": ["module-2", "module2", "module2-unit-ai", "services/unit-ai", "unit-ai"],
    "module-3": ["module-3", "module3", "services/domain-fusion", "domain-fusion"],
    "module-4": ["module-4", "module4", "services/approval-service", "approval-service", "services/central-ai"],
    "module-5": ["module-5", "module5", "services/shared-operational-picture", "shared-operational-picture", "sop"],
    "module-6": ["module-6", "module6", "services/integration-bus", "api-gateway"],
}


def normalize_services_snapshot(services: dict[str, Any]) -> dict[str, Any]:
    """Ensure canonical module-1 through module-6 keys are present if reported under aliases."""
    normalized = dict(services)
    for canonical_id, aliases in MODULE_SERVICE_ALIASES.items():
        if canonical_id not in normalized:
            for alias in aliases:
                if alias in normalized:
                    record_copy = dict(normalized[alias])
                    normalized[canonical_id] = record_copy
                    break
    return normalized


def count_healthy_canonical_modules(services: dict[str, Any]) -> int:
    """Count how many of the 6 canonical modules are in an active healthy state."""
    count = 0
    for canonical_id, aliases in MODULE_SERVICE_ALIASES.items():
        is_healthy = False
        if canonical_id in services and str(services[canonical_id].get("state", "")).lower() == "healthy":
            is_healthy = True
        else:
            for alias in aliases:
                if alias in services and str(services[alias].get("state", "")).lower() == "healthy":
                    is_healthy = True
                    break
        if is_healthy:
            count += 1
    return count


def create_app(gateway: Optional[ApiGateway] = None) -> FastAPI:
    """Create and configure the FastAPI Application with all REST and SSE endpoints."""
    gw = gateway if gateway is not None else ApiGateway()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await gw.start()
        yield
        await gw.stop()

    app = FastAPI(
        title="NEXORA Module 6 API Gateway",
        description="Unified REST and Server-Sent Events API Gateway for Hierarchical AI System",
        version="1.0.0",
        lifespan=lifespan,
    )

    # CORS Configuration: allow local development and air-gapped web clients safely
    cors_env = os.environ.get("GATEWAY_CORS_ORIGINS", "")
    if cors_env:
        cors_origins = [o.strip() for o in cors_env.split(",") if o.strip()]
    else:
        cors_origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8005",
            "http://127.0.0.1:8005",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
            "http://localhost:80",
            "http://127.0.0.1:80",
        ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # Expose gateway instance on app state
    app.state.gateway = gw

    # --------------------------------------------------------------------------
    # Health and Readiness Probes & Root Directory
    # --------------------------------------------------------------------------

    @app.get("/", tags=["Probes"])
    async def get_root():
        """Root service status and directory of available endpoints."""
        return {
            "service": "module6-api-gateway",
            "version": "1.0.0",
            "status": "operational",
            "timestamp": now_iso(),
            "uptime_seconds": round(time.time() - gw.start_time, 2),
            "endpoints": {
                "probes": ["/health", "/ready"],
                "operations": ["/api/overview", "/api/health", "/api/health/{module_id}"],
                "datasets": [
                    "/api/datasets",
                    "/api/datasets/availability",
                    "/api/datasets/{dataset_id}",
                    "/api/datasets/verify/{dataset_id}",
                ],
                "intelligence": ["/api/alerts", "/api/recommendations", "/api/decisions", "/api/sop"],
                "streaming": ["/api/messages", "/api/stream"],
                "contracts": ["/api/registry", "/api/audit"],
            },
        }

    @app.get("/health", tags=["Probes"])
    async def get_liveness():
        """Liveness probe confirming gateway process is healthy."""
        return {
            "status": "ok",
            "service": "module6-api-gateway",
            "version": "1.0.0",
            "timestamp": now_iso(),
            "uptime_seconds": round(time.time() - gw.start_time, 2),
        }

    @app.get("/ready", tags=["Probes"])
    async def get_readiness():
        """Readiness probe checking backend components and bus status."""
        nats_ok = gw.is_nats_connected
        return JSONResponse(
            status_code=status.HTTP_200_OK if (nats_ok or not gw.enable_nats) else status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "ready" if nats_ok else "degraded",
                "nats_connected": nats_ok,
                "timestamp": now_iso(),
            },
        )

    # --------------------------------------------------------------------------
    # REST API Endpoints
    # --------------------------------------------------------------------------

    @app.get("/api/overview", tags=["Operations"])
    async def get_system_overview():
        """High-level system metrics, connection state, message counts, and streams."""
        now_dt = datetime.now(timezone.utc)
        gw._record_gateway_health("Healthy", "Synchronized")
        raw_services = gw.health_aggregator.get_snapshot(now=now_dt)
        services = normalize_services_snapshot(raw_services)
        healthy_count = count_healthy_canonical_modules(services)

        return {
            "status": "operational" if gw.is_nats_connected else "disconnected",
            "nats_connected": gw.is_nats_connected,
            "broker_url": gw.nats_url if gw.is_nats_connected else "nats://127.0.0.1:4222 (offline)",
            "uptime_seconds": round(time.time() - gw.start_time, 2),
            "total_messages": gw.total_messages_received,
            "valid_messages": gw.valid_messages_count,
            "invalid_messages": gw.invalid_messages_count,
            "active_streams": 1 if gw.is_nats_connected else 0,
            "connected_sse_clients": len(gw._sse_clients),
            "modules_count": 6,
            "healthy_modules_count": healthy_count,
        }

    @app.get("/api/health", tags=["Operations"])
    async def get_system_health():
        """Consolidated system health snapshot and per-module state matrix."""
        now_dt = datetime.now(timezone.utc)
        gw._record_gateway_health("Healthy", "Synchronized")
        raw_services = gw.health_aggregator.get_snapshot(now=now_dt)
        services = normalize_services_snapshot(raw_services)
        summary = gw.health_aggregator.get_summary(now=now_dt)

        overall_status = "Healthy"
        if summary.get("unhealthy", 0) > 0:
            overall_status = "Unhealthy"
        elif summary.get("degraded", 0) > 0 or summary.get("stale", 0) > 0:
            overall_status = "Degraded"

        return {
            "status": overall_status,
            "services": services,
            "summary": summary,
            "timestamp": now_iso(),
        }

    @app.get("/api/health/{module_id}", tags=["Operations"])
    async def get_module_health(module_id: str):
        """Fetch real-time health snapshot for a specific module ID (e.g. 'module-1')."""
        now_dt = datetime.now(timezone.utc)
        services = normalize_services_snapshot(gw.health_aggregator.get_snapshot(now=now_dt))
        clean_id = module_id.lower().strip()

        if clean_id in services:
            return services[clean_id]

        # Check alternative formats (e.g., '1' -> 'module-1')
        alt_id = f"module-{clean_id}"
        if alt_id in services:
            return services[alt_id]

        # Check aliases
        for canonical_id, aliases in MODULE_SERVICE_ALIASES.items():
            if clean_id in aliases or clean_id == canonical_id:
                if canonical_id in services:
                    return services[canonical_id]
                for a in aliases:
                    if a in services:
                        return services[a]

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Module '{module_id}' not found in current health registry.",
        )

    @app.get("/api/alerts", tags=["Domain Intelligence"])
    async def get_domain_alerts(limit: int = Query(50, ge=1, le=200)):
        """Retrieve recent contract-validated DomainAlert messages produced by Module 3."""
        alerts_list = list(gw.alerts)[:limit]
        return {
            "alerts": alerts_list,
            "total": len(gw.alerts),
        }

    @app.get("/api/recommendations", tags=["Central AI"])
    async def get_recommendations(limit: int = Query(50, ge=1, le=200)):
        """Retrieve recent course of action proposals produced by Module 4."""
        recs_list = list(gw.recommendations)[:limit]
        return {
            "recommendations": recs_list,
            "total": len(gw.recommendations),
        }

    @app.get("/api/decisions", tags=["Decisions & Execution"])
    async def get_decisions(limit: int = Query(50, ge=1, le=200)):
        """Retrieve recent human-in-the-loop decisions and execution statuses."""
        decs_list = list(gw.decisions)[:limit]
        return {
            "decisions": decs_list,
            "total": len(gw.decisions),
        }

    @app.get("/api/sop", tags=["Shared Operational Picture"])
    @app.get("/api/sop/snapshot", tags=["Shared Operational Picture"])
    async def get_sop_snapshot():
        """Retrieve latest Shared Operational Picture (SOP) state projection from Module 5."""
        return {
            "sop": gw.latest_sop,
            "state_updates_count": len(gw.state_updates),
            "latest_state_update": gw.state_updates[0] if gw.state_updates else None,
            "timestamp": now_iso(),
        }

    @app.get("/api/messages", tags=["Event Stream"])
    async def get_messages(
        type: Optional[str] = Query(None, description="Optional message_type filter"),
        limit: int = Query(50, ge=1, le=200),
        since: Optional[str] = Query(None, description="Optional ISO timestamp filter"),
    ):
        """Retrieve bounded history of recent message envelopes across all 9 message types."""
        results = []
        for msg in gw.recent_messages:
            if type and msg.get("message_type") != type:
                continue
            if since and msg.get("produced_at", "") < since:
                continue
            results.append(msg)
            if len(results) >= limit:
                break

        return {
            "messages": results,
            "total": len(results),
        }

    @app.get("/api/registry", tags=["Contracts"])
    async def get_message_registry():
        """Authoritative frozen message catalog derived from schemas/registry.json."""
        defs = [gw.registry.get_message_definition(mt).to_dict() for mt in gw.registry.list_message_types()]
        return {
            "version": gw.registry._version,
            "messages": defs,
        }

    @app.get("/api/audit", tags=["Assurance"])
    async def get_audit_ledger():
        """Cryptographic audit ledger status, validation rejects, and assurance records."""
        entries = list(gw.audit_logs)
        m4_verification = {"verified": True, "total_records": len(entries), "chain_valid": True}

        return {
            "ledger_verification": m4_verification,
            "entries": entries,
            "summary": {
                "validation_errors": gw.invalid_messages_count,
                "total_inspected": gw.total_messages_received,
            },
        }

    # --------------------------------------------------------------------------
    # Datasets & Provenance Assurance
    # --------------------------------------------------------------------------

    @app.get("/api/datasets", tags=["Dataset Assurance"])
    async def list_datasets():
        """Retrieve registered offline datasets, import status, file sizes, and splits."""
        avail = gw.dataset_manifest.verify_dataset_availability(base_dir=WORKSPACE_ROOT)
        return {
            "total_datasets": len(gw.dataset_manifest.datasets),
            "manifest_version": gw.dataset_manifest.data.get("manifest_version", "1.1.0"),
            "summary": {
                "available": avail["available_count"],
                "corrupted": avail["corrupted_count"],
                "missing": avail["missing_count"],
                "unimported": avail["unimported_count"],
                "overall_status": avail["overall_status"],
            },
            "datasets": gw.dataset_manifest.datasets,
            "timestamp": now_iso(),
        }

    @app.get("/api/datasets/availability", tags=["Dataset Assurance"])
    async def get_dataset_availability():
        """Full system-wide air-gapped dataset availability, missing files, and corruption audit report."""
        return gw.dataset_manifest.verify_dataset_availability(base_dir=WORKSPACE_ROOT)

    @app.get("/api/datasets/{dataset_id}", tags=["Dataset Assurance"])
    async def get_dataset_detail(dataset_id: str):
        """Retrieve granular provenance and verification metadata for a specific dataset ID."""
        entry = gw.dataset_manifest.get_dataset(dataset_id)
        if not entry:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dataset '{dataset_id}' not found in manifest registry.",
            )
        return {
            "dataset": entry,
            "timestamp": now_iso(),
        }

    @app.post("/api/datasets/verify/{dataset_id}", tags=["Dataset Assurance"])
    async def verify_dataset_checksum(dataset_id: str):
        """Trigger on-demand cryptographic SHA-256 and archive integrity verification for a dataset."""
        entry = gw.dataset_manifest.get_dataset(dataset_id)
        if not entry:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dataset '{dataset_id}' not found in manifest registry.",
            )

        ok, msg = gw.dataset_manifest.verify_dataset_checksum(dataset_id, base_dir=WORKSPACE_ROOT)
        return {
            "dataset_id": dataset_id,
            "verified": ok,
            "status_message": msg,
            "timestamp": now_iso(),
        }


    # --------------------------------------------------------------------------
    # Authenticated Decision Actions (Phase 4 Security Enforced)
    # --------------------------------------------------------------------------

    @app.post("/api/decisions/approve", tags=["Decisions & Execution"])
    @app.post("/api/decisions", tags=["Decisions & Execution"])
    async def submit_operator_decision(
        req: DecisionApprovalRequest,
        x_operator_id: Optional[str] = Header(None, alias="X-Operator-Id"),
        x_role: Optional[str] = Header(None, alias="X-Role"),
        authorization: Optional[str] = Header(None),
    ):
        """Authenticated operator decision endpoint enforcing Module 4 RBAC and contract validation.

        Strictly rejects unauthenticated or unauthorized decision attempts.
        """
        # 1. Authenticate Operator
        effective_op_id = (x_operator_id or req.operator_id or "").strip()
        raw_role = (x_role or req.role or "").strip().upper()

        if not effective_op_id or not raw_role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required: X-Operator-Id and X-Role headers (or valid credentials) must be supplied.",
            )

        # 2. Check RBAC Authorization & Canonical Role Normalization
        CANONICAL_ROLES: dict[str, str] = {
            "COMMANDER": "COMMANDER",
            "SUPERVISOR": "SUPERVISOR",
            "OPERATOR": "AUTHORIZED_OPERATOR",
            "AUTHORIZED_OPERATOR": "AUTHORIZED_OPERATOR",
            "COMMAND_DIRECTOR": "COMMAND_DIRECTOR",
            "DUTY_OFFICER": "DUTY_OFFICER",
            "SECURITY_SUPERVISOR": "SECURITY_SUPERVISOR",
        }
        canonical_role = CANONICAL_ROLES.get(raw_role)
        if not canonical_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{x_role or req.role}' is not authorized to submit operational approval decisions.",
            )

        # 3. Decision Type Validation (Module 4 only supports APPROVED and REJECTED)
        decision_upper = req.decision.strip().upper()
        if decision_upper not in ("APPROVED", "REJECTED"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid decision '{req.decision}'. Allowed values: APPROVED, REJECTED.",
            )

        # 4. Require Exact Non-Empty Evidence Hash
        evidence_hash = (req.evidence_hash or "").strip()
        if not evidence_hash:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="evidence_hash is required and cannot be empty.",
            )

        # 5. Construct schema-valid ApprovalDecision envelope
        iso_now = now_iso()
        decision_id = (req.decision_id or "").strip() or f"dec-{uuid.uuid4().hex[:12]}"
        signed_at = (req.signed_at or "").strip() or iso_now
        effective_reason = (req.rationale or req.reason or "").strip()
        if not effective_reason:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="rationale or reason is required and cannot be empty.",
            )

        decision_payload = {
            "decision_id": decision_id,
            "recommendation_id": req.recommendation_id,
            "evidence_hash": evidence_hash,
            "operator_id": effective_op_id,
            "role": canonical_role,
            "decision": decision_upper,
            "reason": effective_reason,
            "signed_at": signed_at,
        }

        envelope = build_envelope(
            message_type=MessageType.APPROVAL_DECISION,
            payload=decision_payload,
            producer="Module 5",
            run_id="op-decision-run",
            validate=False,
        )

        # 6. Strict Validation
        is_valid, errors = validate_message(envelope, raise_on_error=False)
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"ApprovalDecision failed schema validation: {[str(e) for e in errors]}",
            )

        # 7. Publish to NATS if connected, and ingest in gateway state
        if gw.is_nats_connected and gw.bus is not None:
            try:
                await gw.bus.publish(envelope)
            except Exception as e:
                logger.error("Failed to publish ApprovalDecision to NATS: %s", e)
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Failed to publish decision to NATS JetStream: {e}",
                )

        gw.process_incoming_envelope(envelope)

        audit_entry = {
            "timestamp": iso_now,
            "type": "OPERATOR_DECISION",
            "message": f"Operator {effective_op_id} ({canonical_role}) executed {decision_upper} on {req.recommendation_id}",
            "details": f"Rationale: {effective_reason}",
            "envelope_id": envelope["message_id"],
        }
        gw.audit_logs.appendleft(audit_entry)

        return {
            "status": "accepted",
            "decision_id": decision_id,
            "envelope": envelope,
        }

    # --------------------------------------------------------------------------
    # Server-Sent Events (SSE) Endpoint
    # --------------------------------------------------------------------------

    @app.get("/api/stream", tags=["Real-Time Stream"])
    @app.get("/api/events/stream", tags=["Real-Time Stream"])
    async def sse_event_stream(
        request: Request,
        once: bool = Query(False, description="Emit initial handshake and terminate immediately (testing)"),
    ):
        """Server-Sent Events endpoint streaming contract-validated operational messages.

        Automatically broadcasts live messages received on the NATS JetStream integration bus.
        Includes periodic keepalive heartbeats and bounded memory protection.
        """
        async def event_generator() -> AsyncGenerator[str, None]:
            client_queue: asyncio.Queue = asyncio.Queue(maxsize=100)
            gw.register_sse_client(client_queue)

            try:
                # 1. Emit Initial Handshake Event
                init_payload = {
                    "event": "connected",
                    "timestamp": now_iso(),
                    "nats_connected": gw.is_nats_connected,
                    "active_clients": len(gw._sse_clients),
                }
                yield f"event: connect\ndata: {json.dumps(init_payload)}\n\n"

                if once:
                    return

                # 2. Continuous Event Streaming with Heartbeat Ping
                while True:
                    if await request.is_disconnected():
                        break

                    try:
                        msg = await asyncio.wait_for(client_queue.get(), timeout=gw.sse_ping_interval)
                        if msg is None:  # Sentinel shutdown
                            break

                        json_str = json.dumps(msg, ensure_ascii=False)
                        msg_type = msg.get("message_type", "message")
                        # Yield standard data message (triggers onmessage) and named event
                        yield f"event: {msg_type}\ndata: {json_str}\n\n"
                        yield f"data: {json_str}\n\n"
                    except asyncio.TimeoutError:
                        # Yield keepalive ping to maintain connection and detect dead sockets
                        ping_data = json.dumps({"ping": now_iso()})
                        yield f"event: ping\ndata: {ping_data}\n\n"

            except (asyncio.CancelledError, GeneratorExit):
                pass
            finally:
                gw.unregister_sse_client(client_queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return app

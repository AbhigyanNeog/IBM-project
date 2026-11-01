"""Transport Ingress Runner and REST API Server for Module 4.

Module 4 — Central AI & Human Approval Service.

Coordinates:
- Standalone REST client polling from Module 3 (GET http://localhost:8003/alerts)
- REST API server providing endpoints for:
    * Health check (/health) matching service_health.schema.json
    * DomainAlert ingestion (/alerts/domain or /events/domain-alert)
    * Active Module 3 polling trigger (/poll/module3)
    * Central Operational Picture (/cop, /cop/envelope, /operational-picture)
    * Human operator ApprovalDecision submission (/decisions, /decisions/approval)
    * Recommendations query (/recommendations, /recommendations/{id})
- Strict non-execution: Generates proposals only, never triggers operational actuation.
- Zero mandatory external dependencies (built on Python standard library http.server and urllib).
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from typing import Any, List, Optional, Union

from services.approval.contracts import (
    ApprovalDecision,
    DecisionStatus,
    DomainAlert,
    EventEnvelope,
    Recommendation,
    ServiceHealth,
)
from services.approval.cop import CentralOperationalPicture
from services.approval.service import ApprovalService
from services.approval.storage import ApprovalStorageProtocol, SQLiteApprovalStorage

logger = logging.getLogger("approval_runner")


def _current_iso_timestamp() -> str:
    """Generate current UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Module 3 REST Client
# ---------------------------------------------------------------------------

class Module3RestClient:
    """REST client communicating with Module 3 (Domain Fusion & Explainable Risk).

    Default address aligns with Module 3 config: http://localhost:8003.
    """

    def __init__(self, base_url: str = "http://localhost:8003", timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def fetch_alerts(self, status_filter: Optional[str] = None) -> list[dict[str, Any]]:
        """Fetch active or historical DomainAlerts from Module 3 REST endpoint.

        Module 3 route: GET /alerts or GET /alerts?status_filter={filter}
        Returns a bare list of DomainAlert dictionaries.
        """
        url = f"{self.base_url}/alerts"
        if status_filter:
            params = urllib.parse.urlencode({"status_filter": status_filter})
            url = f"{url}?{params}"

        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, list):
                    return data
                elif isinstance(data, dict):
                    # In case Module 3 returns a wrapped dict
                    return [data]
                return []
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning(f"Failed to fetch alerts from Module 3 at {url}: {exc}")
            raise ConnectionError(f"Module 3 unavailable at {url}: {exc}") from exc

    def fetch_alert_by_id(self, alert_id: str) -> dict[str, Any]:
        """Fetch specific DomainAlert from Module 3 by alert_id.

        Module 3 route: GET /alerts/{alert_id}
        """
        url = f"{self.base_url}/alerts/{urllib.parse.quote(alert_id)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning(f"Failed to fetch alert '{alert_id}' from Module 3: {exc}")
            raise ConnectionError(f"Module 3 unavailable: {exc}") from exc

    def check_health(self) -> dict[str, Any]:
        """Fetch Module 3 health status.

        Module 3 route: GET /health
        """
        url = f"{self.base_url}/health"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning(f"Failed to query Module 3 health at {url}: {exc}")
            raise ConnectionError(f"Module 3 unavailable: {exc}") from exc


# ---------------------------------------------------------------------------
# Approval Service Runner Coordinator
# ---------------------------------------------------------------------------

class ApprovalServiceRunner:
    """Integration coordinator and adapter for Module 4 ApprovalService.

    Provides high-level APIs for:
    - Ingesting incoming alerts from Module 3
    - Querying the Central Operational Picture
    - Submitting human approval/rejection decisions
    - Polling Module 3 periodically
    """

    def __init__(
        self,
        service: Optional[ApprovalService] = None,
        module3_client: Optional[Module3RestClient] = None,
        db_path: str = "data/approval_service.db",
    ) -> None:
        if service is not None:
            self.service = service
        else:
            storage = SQLiteApprovalStorage(db_path=db_path)
            self.service = ApprovalService(storage=storage)

        self.module3_client = module3_client or Module3RestClient()

    def ingest_domain_alerts(
        self,
        payload: Union[list[dict[str, Any]], dict[str, Any], EventEnvelope, DomainAlert],
        *,
        reference_time_iso: Optional[str] = None,
    ) -> EventEnvelope:
        """Ingest DomainAlerts from Module 3 and return emitted Recommendation EventEnvelope.

        Supports bare lists, dicts, EventEnvelopes, and DomainAlert instances.
        """
        return self.service.process_domain_alert(payload, reference_time_iso=reference_time_iso)

    def poll_and_ingest(
        self,
        status_filter: Optional[str] = None,
        *,
        reference_time_iso: Optional[str] = None,
    ) -> list[EventEnvelope]:
        """Poll Module 3 for active alerts, ingest them, and return generated recommendations.

        When status_filter is omitted or None, defaults to 'ACTIVE' so that historical
        inactive alerts (e.g. EXPIRED, SUPERSEDED) are not fetched during automated polling.
        Any explicitly supplied status filter is preserved unchanged.
        """
        effective_filter = "ACTIVE" if status_filter is None else status_filter
        alerts = self.module3_client.fetch_alerts(status_filter=effective_filter)
        if not alerts:
            return []

        rec_env = self.service.process_domain_alert(alerts, reference_time_iso=reference_time_iso)
        return [rec_env]

    def submit_approval_decision(
        self,
        decision_input: Union[dict[str, Any], EventEnvelope, ApprovalDecision],
        *,
        reference_time_iso: Optional[str] = None,
    ) -> EventEnvelope:
        """Process incoming human operator decision and return emitted DecisionStatus envelope.

        Validates operator permissions, evidence hash, validity window, replay protection.
        Strictly preserves the non-execution invariant.
        """
        if isinstance(decision_input, EventEnvelope):
            envelope = decision_input
        elif isinstance(decision_input, ApprovalDecision):
            envelope = EventEnvelope(
                message_id=str(uuid.uuid4()),
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id=str(uuid.uuid4()),
                producer="module-5-operator-ui",
                produced_at=_current_iso_timestamp(),
                correlation_id=decision_input.decision_id,
                causation_id=decision_input.recommendation_id,
                payload=decision_input.to_dict(),
            )
        elif isinstance(decision_input, dict):
            if "payload" in decision_input and "message_type" in decision_input:
                envelope = EventEnvelope.from_dict(decision_input)
            else:
                # Bare ApprovalDecision dictionary
                envelope = EventEnvelope(
                    message_id=str(uuid.uuid4()),
                    message_type="ApprovalDecision",
                    schema_version="1.0.0",
                    run_id=str(uuid.uuid4()),
                    producer="module-5-operator-ui",
                    produced_at=_current_iso_timestamp(),
                    correlation_id=str(decision_input.get("decision_id", uuid.uuid4())),
                    causation_id=str(decision_input.get("recommendation_id", "")),
                    payload=decision_input,
                )
        else:
            raise ValueError(f"Unsupported decision input type: {type(decision_input).__name__}")

        return self.service.process_approval_decision(envelope, reference_time_iso=reference_time_iso)

    def get_cop(
        self,
        *,
        reference_time_iso: Optional[str] = None,
        zone_filter: Optional[str] = None,
    ) -> CentralOperationalPicture:
        """Query the Central Operational Picture snapshot."""
        return self.service.get_central_operational_picture(
            reference_time_iso=reference_time_iso,
            zone_filter=zone_filter,
        )

    def get_service_health(self) -> ServiceHealth:
        """Retrieve standardized ServiceHealth contract."""
        return self.service.get_service_health()

    def get_recommendations(self) -> list[dict[str, Any]]:
        """Retrieve all recommendations stored in persistence."""
        recs = self.service.storage.get_all_recommendations()
        return [r.to_dict() for r in recs.values()]

    def get_recommendation_by_id(self, recommendation_id: str) -> Optional[dict[str, Any]]:
        """Retrieve recommendation details and lineage."""
        rec = self.service.storage.get_recommendation(recommendation_id)
        if rec is None:
            return None
        from services.approval.cop import CentralOperationalPictureService
        cop_svc = CentralOperationalPictureService(storage=self.service.storage, service=self.service)
        lineage = cop_svc.get_evidence_lineage(recommendation_id)
        res = rec.to_dict()
        if lineage:
            res["evidence_lineage"] = lineage.to_dict()
        return res


# ---------------------------------------------------------------------------
# Embedded Standard Library HTTP Server
# ---------------------------------------------------------------------------

class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """Threaded HTTP server to handle concurrent requests without deadlocks."""
    daemon_threads = True
    allow_reuse_address = True


def make_request_handler(
    runner: ApprovalServiceRunner,
    *,
    api_token: Optional[str] = None,
    protect_reads: bool = False,
):
    """Factory creating an HTTP request handler bound to the ApprovalServiceRunner.

    Authentication Security Model:
    - Service-Level Authentication: If api_token is configured (or found in MODULE4_API_KEY /
      MODULE4_BEARER_TOKEN), incoming requests to protected endpoints MUST supply
      a valid 'Authorization: Bearer <token>' header. Comparison is performed in constant time.
    - Operator Identity Distinction: Possession of a valid service Bearer token confirms
      transport-level service authorization. It DOES NOT independently verify or prove the identity
      of the individual human operator specified in JSON payloads (e.g., operator_id or role).
    """
    effective_token = api_token if api_token is not None else (
        os.environ.get("MODULE4_API_KEY") or os.environ.get("MODULE4_BEARER_TOKEN")
    )

    class ApprovalRequestHandler(BaseHTTPRequestHandler):
        def _send_json_response(self, status_code: int, data: Any) -> None:
            payload_bytes = json.dumps(data, indent=2).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload_bytes)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.end_headers()
            self.wfile.write(payload_bytes)

        def _send_error(self, status_code: int, message: str) -> None:
            self._send_json_response(status_code, {"error": message, "status": "error"})

        def _check_authenticated(self) -> bool:
            """Validate Bearer token for protected endpoints using constant-time comparison."""
            if not effective_token:
                return True

            auth_header = self.headers.get("Authorization")
            if not auth_header:
                err_bytes = json.dumps({
                    "error": "Unauthorized: Missing Authorization header with Bearer token.",
                    "status": "unauthorized",
                }).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(err_bytes)))
                self.send_header("WWW-Authenticate", 'Bearer realm="module-4-approval-service", error="missing_token"')
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.end_headers()
                self.wfile.write(err_bytes)
                return False

            parts = auth_header.strip().split(" ", 1)
            if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
                err_bytes = json.dumps({
                    "error": "Unauthorized: Malformed Authorization header. Expected 'Bearer <token>'.",
                    "status": "unauthorized",
                }).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(err_bytes)))
                self.send_header("WWW-Authenticate", 'Bearer realm="module-4-approval-service", error="invalid_token"')
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.end_headers()
                self.wfile.write(err_bytes)
                return False

            incoming_token = parts[1].strip()
            if not secrets.compare_digest(incoming_token, effective_token):
                err_bytes = json.dumps({
                    "error": "Unauthorized: Invalid Bearer token.",
                    "status": "unauthorized",
                }).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(err_bytes)))
                self.send_header("WWW-Authenticate", 'Bearer realm="module-4-approval-service", error="invalid_token"')
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.end_headers()
                self.wfile.write(err_bytes)
                return False

            return True

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")
            query = urllib.parse.parse_qs(parsed.query)

            # 1. Health check: GET /health (ALWAYS unauthenticated for orchestrator probes)
            if path in {"/health", ""}:
                health = runner.get_service_health()
                self._send_json_response(200, health.to_dict())
                return

            # Check read protection for sensitive operational routes if configured
            if protect_reads and not self._check_authenticated():
                return

            # 2. Central Operational Picture: GET /cop or GET /operational-picture
            if path in {"/cop", "/operational-picture"}:
                ref_time = query.get("reference_time", [None])[0]
                zone = query.get("zone", [None])[0]
                cop = runner.get_cop(reference_time_iso=ref_time, zone_filter=zone)
                self._send_json_response(200, cop.to_dict())
                return

            # 3. COP Envelope: GET /cop/envelope
            if path == "/cop/envelope":
                ref_time = query.get("reference_time", [None])[0]
                zone = query.get("zone", [None])[0]
                cop = runner.get_cop(reference_time_iso=ref_time, zone_filter=zone)
                self._send_json_response(200, cop.export_cop_envelope().to_dict())
                return

            # 4. Recommendations collection: GET /recommendations
            if path == "/recommendations":
                recs = runner.get_recommendations()
                self._send_json_response(200, recs)
                return

            # 5. Single Recommendation: GET /recommendations/{id}
            if path.startswith("/recommendations/"):
                rec_id = path[len("/recommendations/") :]
                rec_data = runner.get_recommendation_by_id(rec_id)
                if rec_data is None:
                    self._send_error(404, f"Recommendation '{rec_id}' not found.")
                else:
                    self._send_json_response(200, rec_data)
                return

            self._send_error(404, f"Unknown route: {path}")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")

            # Always drain the incoming request body before authentication check
            # to prevent connection reset (WinError 10053) on unconsumed streams.
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""

            # All state-changing POST endpoints require authentication when enabled
            if not self._check_authenticated():
                return

            body: Any = None
            if body_bytes:
                try:
                    body = json.loads(body_bytes.decode("utf-8"))
                except json.JSONDecodeError as exc:
                    self._send_error(400, f"Malformed JSON payload: {exc}")
                    return

            # 1. Ingest DomainAlerts: POST /alerts/domain or POST /events/domain-alert
            if path in {"/alerts/domain", "/events/domain-alert"}:
                if body is None:
                    self._send_error(400, "Empty request body. Expected DomainAlert payload.")
                    return
                try:
                    out_env = runner.ingest_domain_alerts(body)
                    self._send_json_response(200, out_env.to_dict())
                except (ValueError, KeyError) as exc:
                    self._send_error(400, f"Malformed alert payload: {exc}")
                except Exception as exc:
                    logger.exception("Unexpected error in alert ingestion")
                    self._send_error(500, "Internal server error")
                return

            # 2. Trigger Active Poll from Module 3: POST /poll/module3
            if path == "/poll/module3":
                status_filter = None
                if isinstance(body, dict):
                    status_filter = body.get("status_filter")
                try:
                    envelopes = runner.poll_and_ingest(status_filter=status_filter)
                    self._send_json_response(
                        200,
                        {
                            "status": "success",
                            "recommendations_generated": len(envelopes),
                            "envelopes": [e.to_dict() for e in envelopes],
                        },
                    )
                except ConnectionError as exc:
                    self._send_error(502, f"Module 3 upstream connection failed: {exc}")
                except Exception as exc:
                    self._send_error(500, "Internal server error")
                return

            # 3. Submit ApprovalDecision: POST /decisions or POST /decisions/approval
            if path in {"/decisions", "/decisions/approval"}:
                if body is None:
                    self._send_error(400, "Empty request body. Expected ApprovalDecision payload.")
                    return
                try:
                    status_env = runner.submit_approval_decision(body)
                    self._send_json_response(200, status_env.to_dict())
                except (ValueError, KeyError) as exc:
                    self._send_error(400, f"Malformed decision payload: missing or invalid field {exc}")
                except Exception as exc:
                    logger.exception("Unexpected error in decision processing")
                    self._send_error(500, "Internal server error")
                return

            self._send_error(404, f"Unknown route: {path}")

        def log_message(self, format: str, *args: Any) -> None:
            # Silence default console spam
            pass

    return ApprovalRequestHandler


class ApprovalHttpServer:
    """Standalone HTTP Server wrapper for Module 4."""

    def __init__(
        self,
        runner: ApprovalServiceRunner,
        host: str = "127.0.0.1",
        port: int = 8004,
        *,
        api_token: Optional[str] = None,
        protect_reads: bool = False,
    ) -> None:
        self.runner = runner
        self.host = host
        self.port = port
        self.api_token = api_token if api_token is not None else (
            os.environ.get("MODULE4_API_KEY") or os.environ.get("MODULE4_BEARER_TOKEN")
        )
        self.protect_reads = protect_reads or (
            os.environ.get("MODULE4_PROTECT_READS", "").lower() in {"1", "true", "yes"}
        )
        handler_cls = make_request_handler(runner, api_token=self.api_token, protect_reads=self.protect_reads)
        self.server = ThreadedHTTPServer((host, port), handler_cls)
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start the HTTP server in a background daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()
        logger.info(f"Module 4 Approval Server running at http://{self.host}:{self.port}")

    def stop(self) -> None:
        """Stop and shut down the HTTP server."""
        self.server.shutdown()
        self.server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        logger.info("Module 4 Approval Server stopped.")

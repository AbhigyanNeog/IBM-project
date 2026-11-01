"""Regression tests for Module 4 REST API Security and Bearer Authentication.

Verifies:
1. Authentication disabled: default configuration permits backward-compatible access.
2. Authentication enabled: missing Authorization header returns HTTP 401.
3. Authentication enabled: invalid Bearer token returns HTTP 401.
4. Authentication enabled: valid Bearer token is accepted with HTTP 200.
5. Malformed Authorization headers (missing scheme, wrong scheme, empty token) return HTTP 401.
6. All state-changing POST endpoints (/decisions, /decisions/approval, /alerts/domain, /events/domain-alert, /poll/module3) require authentication.
7. CORS preflight OPTIONS requests succeed without requiring Authorization header.
8. GET /health remains universally accessible without credentials for orchestrator probes.
9. GET endpoint read protection is configurable (sensitive reads protected when enabled).
10. Environment variable configuration (MODULE4_BEARER_TOKEN / MODULE4_API_KEY).
11. Operator identity distinction: valid service token does not bypass role-based authorization checks.
12. Replay protection and audit integrity remain fully enforced when authentication is enabled.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid
from typing import Any, Optional

from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
from services.approval.contracts import (
    ApprovalDecision,
    DecisionType,
    DomainAlert,
    EventEnvelope,
    RecommendationStatus,
)
from services.approval.evidence import compute_module3_evidence_hash
from services.approval.runner import (
    ApprovalHttpServer,
    ApprovalServiceRunner,
)
from services.approval.service import ApprovalService
from services.approval.storage import InMemoryApprovalStorage


def _get_free_port() -> int:
    """Find an available TCP port for local loopback testing."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_sample_domain_alert(alert_id: str = "ALT-AUTH-001") -> dict:
    sup = ["EVT-AUTH-1", "EVT-AUTH-2"]
    con = []
    risk_score = 0.85
    confidence = 0.90
    ev_hash = compute_module3_evidence_hash(sup, con, risk_score, confidence)
    return {
        "alert_id": alert_id,
        "fusion_run_id": "RUN-AUTH-001",
        "primary_class": "unauthorized_entry",
        "zone": "ZONE_PERIMETER",
        "risk_level": "HIGH",
        "risk_score": risk_score,
        "confidence": confidence,
        "supporting_event_ids": sup,
        "contradicting_event_ids": con,
        "participating_sources": ["sensor-01"],
        "explanation": "Perimeter breach detected.",
        "missing_evidence": [],
        "evidence_hash": ev_hash,
        "created_at": "2026-11-01T10:00:00Z",
        "valid_until": "2026-11-01T14:00:00Z",
        "status": "ACTIVE",
    }


class TestApiBearerAuthentication(unittest.TestCase):
    """Test suite for configurable Bearer token authentication in runner."""

    TEST_TOKEN = "test-secret-bearer-token-12345"

    def setUp(self) -> None:
        self.storage = InMemoryApprovalStorage()
        self.auth_policy = ConfigurableAuthorizationPolicy(
            role_permissions={
                "CHIEF_ENGINEER": RolePermission(can_approve=True, can_reject=True),
                "OBSERVER_READ_ONLY": RolePermission(can_approve=False, can_reject=False),
            },
            default_allow=False,
        )
        self.service = ApprovalService(storage=self.storage, auth_policy=self.auth_policy)
        self.runner = ApprovalServiceRunner(service=self.service)

    def _start_server(
        self,
        api_token: Optional[str] = None,
        protect_reads: bool = False,
    ) -> tuple[ApprovalHttpServer, str]:
        port = _get_free_port()
        server = ApprovalHttpServer(
            self.runner,
            host="127.0.0.1",
            port=port,
            api_token=api_token,
            protect_reads=protect_reads,
        )
        server.start()
        base_url = f"http://127.0.0.1:{port}"
        return server, base_url

    def _request(
        self,
        url: str,
        method: str = "GET",
        data: Optional[Any] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> tuple[int, dict[str, Any], dict[str, str]]:
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)

        body_bytes = None
        if data is not None:
            body_bytes = json.dumps(data).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                resp_headers = dict(resp.headers)
                raw = resp.read().decode("utf-8")
                parsed = json.loads(raw) if raw.strip() else {}
                return resp.status, parsed, resp_headers
        except urllib.error.HTTPError as exc:
            resp_headers = dict(exc.headers)
            raw = exc.read().decode("utf-8")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = {"raw": raw}
            return exc.code, parsed, resp_headers

    def test_auth_disabled_by_default(self) -> None:
        """When api_token is None, unauthenticated POST requests succeed."""
        server, base_url = self._start_server(api_token=None)
        try:
            alert = [_make_sample_domain_alert("ALT-OPEN-1")]
            code, body, _ = self._request(f"{base_url}/alerts/domain", method="POST", data=alert)
            self.assertEqual(code, 200)
            self.assertEqual(body["message_type"], "Recommendation")
        finally:
            server.stop()

    def test_auth_enabled_missing_token_returns_401(self) -> None:
        """When auth is enabled, missing Authorization header returns HTTP 401."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            alert = [_make_sample_domain_alert("ALT-SEC-1")]
            code, body, headers = self._request(f"{base_url}/alerts/domain", method="POST", data=alert)
            self.assertEqual(code, 401)
            self.assertEqual(body["status"], "unauthorized")
            self.assertIn("WWW-Authenticate", headers)
            self.assertIn("missing_token", headers["WWW-Authenticate"])
        finally:
            server.stop()

    def test_auth_enabled_invalid_token_returns_401(self) -> None:
        """When auth is enabled, wrong token returns HTTP 401 and does NOT leak expected token."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            alert = [_make_sample_domain_alert("ALT-SEC-2")]
            bad_headers = {"Authorization": "Bearer completely-wrong-token-9999"}
            code, body, headers = self._request(
                f"{base_url}/alerts/domain",
                method="POST",
                data=alert,
                headers=bad_headers,
            )
            self.assertEqual(code, 401)
            self.assertEqual(body["status"], "unauthorized")
            self.assertIn("invalid_token", headers["WWW-Authenticate"])
            # Ensure error does not expose the true token
            self.assertNotIn(self.TEST_TOKEN, str(body))
        finally:
            server.stop()

    def test_auth_enabled_valid_token_accepted(self) -> None:
        """When auth is enabled, valid Bearer token returns HTTP 200."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            alert = [_make_sample_domain_alert("ALT-SEC-3")]
            good_headers = {"Authorization": f"Bearer {self.TEST_TOKEN}"}
            code, body, _ = self._request(
                f"{base_url}/alerts/domain",
                method="POST",
                data=alert,
                headers=good_headers,
            )
            self.assertEqual(code, 200)
            self.assertEqual(body["message_type"], "Recommendation")
        finally:
            server.stop()

    def test_malformed_authorization_headers_rejected(self) -> None:
        """Malformed Authorization headers (Basic, missing token, wrong format) return 401."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            malformed_cases = [
                "Basic dXNlcjpwYXNz",
                "Bearer",
                "Bearer   ",
                "Token abcdef",
                "secret-token-without-scheme",
            ]
            for header_val in malformed_cases:
                with self.subTest(header=header_val):
                    code, body, headers = self._request(
                        f"{base_url}/alerts/domain",
                        method="POST",
                        data=[_make_sample_domain_alert()],
                        headers={"Authorization": header_val},
                    )
                    self.assertEqual(code, 401)
                    self.assertIn("invalid_token", headers.get("WWW-Authenticate", ""))
        finally:
            server.stop()

    def test_all_state_changing_post_endpoints_require_auth(self) -> None:
        """All state-changing POST endpoints reject unauthenticated calls."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            endpoints = [
                ("/decisions", {"decision_id": "D1"}),
                ("/decisions/approval", {"decision_id": "D2"}),
                ("/alerts/domain", [_make_sample_domain_alert()]),
                ("/events/domain-alert", _make_sample_domain_alert()),
                ("/poll/module3", {}),
            ]
            for path, payload in endpoints:
                with self.subTest(endpoint=path):
                    code, body, headers = self._request(
                        f"{base_url}{path}",
                        method="POST",
                        data=payload,
                    )
                    self.assertEqual(code, 401)
                    self.assertIn("missing_token", headers.get("WWW-Authenticate", ""))
        finally:
            server.stop()

    def test_cors_options_preflight_succeeds_unauthenticated(self) -> None:
        """CORS preflight OPTIONS requests succeed without requiring Authorization header."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            code, _, headers = self._request(f"{base_url}/decisions", method="OPTIONS")
            self.assertEqual(code, 204)
            self.assertIn("Access-Control-Allow-Origin", headers)
            self.assertIn("Access-Control-Allow-Headers", headers)
            self.assertIn("Authorization", headers["Access-Control-Allow-Headers"])
        finally:
            server.stop()

    def test_get_health_always_unauthenticated(self) -> None:
        """GET /health remains unauthenticated for orchestrator probes even when auth is active."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN, protect_reads=True)
        try:
            code, body, _ = self._request(f"{base_url}/health", method="GET")
            self.assertEqual(code, 200)
            self.assertEqual(body["state"], "HEALTHY")
            self.assertEqual(body["service_id"], "module-4-approval-service")
        finally:
            server.stop()

    def test_read_protection_configurable(self) -> None:
        """Sensitive read endpoints require token when protect_reads=True, but are public when False."""
        # Case A: protect_reads=False (default)
        server_open, url_open = self._start_server(api_token=self.TEST_TOKEN, protect_reads=False)
        try:
            code, cop, _ = self._request(f"{url_open}/cop", method="GET")
            self.assertEqual(code, 200)
            code, recs, _ = self._request(f"{url_open}/recommendations", method="GET")
            self.assertEqual(code, 200)
        finally:
            server_open.stop()

        # Case B: protect_reads=True
        server_prot, url_prot = self._start_server(api_token=self.TEST_TOKEN, protect_reads=True)
        try:
            # Without token -> 401
            code, _, _ = self._request(f"{url_prot}/cop", method="GET")
            self.assertEqual(code, 401)
            code, _, _ = self._request(f"{url_prot}/recommendations", method="GET")
            self.assertEqual(code, 401)

            # With token -> 200
            auth_header = {"Authorization": f"Bearer {self.TEST_TOKEN}"}
            code, cop, _ = self._request(f"{url_prot}/cop", method="GET", headers=auth_header)
            self.assertEqual(code, 200)
            code, recs, _ = self._request(f"{url_prot}/recommendations", method="GET", headers=auth_header)
            self.assertEqual(code, 200)
        finally:
            server_prot.stop()

    def test_environment_variable_configuration(self) -> None:
        """Server automatically configures token from MODULE4_BEARER_TOKEN environment variable."""
        env_token = "env-secret-token-xyz-987"
        old_val = os.environ.get("MODULE4_BEARER_TOKEN")
        os.environ["MODULE4_BEARER_TOKEN"] = env_token
        try:
            port = _get_free_port()
            server = ApprovalHttpServer(self.runner, host="127.0.0.1", port=port)
            server.start()
            base_url = f"http://127.0.0.1:{port}"
            try:
                # Without token -> 401
                code, _, _ = self._request(
                    f"{base_url}/alerts/domain",
                    method="POST",
                    data=[_make_sample_domain_alert()],
                )
                self.assertEqual(code, 401)

                # With env token -> 200
                code, body, _ = self._request(
                    f"{base_url}/alerts/domain",
                    method="POST",
                    data=[_make_sample_domain_alert()],
                    headers={"Authorization": f"Bearer {env_token}"},
                )
                self.assertEqual(code, 200)
            finally:
                server.stop()
        finally:
            if old_val is not None:
                os.environ["MODULE4_BEARER_TOKEN"] = old_val
            else:
                os.environ.pop("MODULE4_BEARER_TOKEN", None)

    def test_operator_identity_not_conflated_with_service_auth(self) -> None:
        """Valid Bearer token authenticates the transport, but does NOT bypass operator RBAC validation."""
        server, base_url = self._start_server(api_token=self.TEST_TOKEN)
        try:
            # 1. Ingest alert using valid Bearer token
            alert = [_make_sample_domain_alert("ALT-IDENTITY-1")]
            code, rec_env, _ = self._request(
                f"{base_url}/alerts/domain",
                method="POST",
                data=alert,
                headers={"Authorization": f"Bearer {self.TEST_TOKEN}"},
            )
            self.assertEqual(code, 200)
            rec_id = rec_env["payload"]["recommendation_id"]
            ev_hash = rec_env["payload"]["evidence_hash"]

            # 2. Caller possesses valid Bearer token, but asserts an unauthorized role (OBSERVER_READ_ONLY)
            unauth_decision = {
                "decision_id": f"DEC-UNAUTH-{uuid.uuid4()}",
                "recommendation_id": rec_id,
                "operator_id": "IMPOSTER-OP-99",
                "role": "OBSERVER_READ_ONLY",
                "decision": "APPROVED",
                "reason": "Imposter attempting approval using service token.",
                "evidence_hash": ev_hash,
                "signed_at": "2026-11-01T11:00:00Z",
            }

            code, status_resp, _ = self._request(
                f"{base_url}/decisions",
                method="POST",
                data=unauth_decision,
                headers={"Authorization": f"Bearer {self.TEST_TOKEN}"},
            )
            # Transport accepted (200), but decision validation failed (Rejected)
            self.assertEqual(code, 200)
            self.assertEqual(status_resp["message_type"], "DecisionStatus")
            self.assertEqual(status_resp["payload"]["status"], "Rejected")
            self.assertIn("Operator authorization failed", status_resp["payload"]["reason"])

            # 3. Caller asserts an authorized role (CHIEF_ENGINEER)
            auth_decision = dict(unauth_decision)
            auth_decision["decision_id"] = f"DEC-AUTH-{uuid.uuid4()}"
            auth_decision["operator_id"] = "CHIEF-01"
            auth_decision["role"] = "CHIEF_ENGINEER"
            auth_decision["reason"] = "Authorized chief engineer approval."

            code, auth_resp, _ = self._request(
                f"{base_url}/decisions",
                method="POST",
                data=auth_decision,
                headers={"Authorization": f"Bearer {self.TEST_TOKEN}"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(auth_resp["payload"]["status"], "Approved")

            # 4. Replay of same decision_id is rejected by replay protection
            code, replay_resp, _ = self._request(
                f"{base_url}/decisions",
                method="POST",
                data=auth_decision,
                headers={"Authorization": f"Bearer {self.TEST_TOKEN}"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(replay_resp["payload"]["status"], "Rejected")
            self.assertIn("already been processed", replay_resp["payload"]["reason"])
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()

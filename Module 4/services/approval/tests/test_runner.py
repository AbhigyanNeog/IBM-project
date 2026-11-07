"""Tests for GAP-M4-02: Transport Runner and REST API Server for Module 4.

Module 4 — Central AI & Human Approval Service.
"""

from __future__ import annotations

import json
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
from services.approval.contracts import (
    ApprovalDecision,
    DecisionType,
    DomainAlert,
    EventEnvelope,
    Recommendation,
    RecommendationStatus,
)
from services.approval.evidence import compute_module3_evidence_hash
from services.approval.runner import (
    ApprovalHttpServer,
    ApprovalServiceRunner,
    Module3RestClient,
)
from services.approval.service import ApprovalService
from services.approval.storage import InMemoryApprovalStorage, SQLiteApprovalStorage


def _get_free_port() -> int:
    """Find an available TCP port for local loopback testing."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_sample_domain_alert(alert_id: str = "ALT-001", risk_score: float = 0.85, confidence: float = 0.90) -> dict:
    """Helper creating a fully compliant Module 3 DomainAlert dictionary."""
    sup = ["EVT-101", "EVT-102"]
    con = []
    ev_hash = compute_module3_evidence_hash(sup, con, risk_score, confidence)
    c_at = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    v_until = (datetime.now(timezone.utc) + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "alert_id": alert_id,
        "fusion_run_id": "RUN-001",
        "primary_class": "backpack",
        "zone": "RESTRICTED_ZONE_ALPHA",
        "risk_level": "HIGH",
        "risk_score": risk_score,
        "confidence": confidence,
        "supporting_event_ids": sup,
        "contradicting_event_ids": con,
        "participating_sources": ["cam-01"],
        "spatial_estimate": {"x": 2.5, "y": 3.0, "z": 0.0, "zone": "RESTRICTED_ZONE_ALPHA", "uncertainty_radius_m": 0.4},
        "explanation": "Detected backpack in restricted zone.",
        "missing_evidence": [],
        "evidence_hash": ev_hash,
        "created_at": c_at,
        "valid_until": v_until,
        "status": "ACTIVE",
    }


class TestModule3RestClient(unittest.TestCase):
    """Test Module 3 REST Client behavior and error handling."""

    def test_fetch_alerts_successful_mock(self):
        client = Module3RestClient(base_url="http://mock-module3:8003")
        sample_alerts = [_make_sample_domain_alert()]

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(sample_alerts).encode("utf-8")
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            alerts = client.fetch_alerts()
            self.assertEqual(len(alerts), 1)
            self.assertEqual(alerts[0]["alert_id"], "ALT-001")

    def test_fetch_alerts_connection_error_raises_clean_exception(self):
        client = Module3RestClient(base_url="http://127.0.0.1:59999")  # Non-listening port
        with self.assertRaises(ConnectionError) as ctx:
            client.fetch_alerts()
        self.assertIn("Module 3 unavailable", str(ctx.exception))


class TestApprovalServiceRunner(unittest.TestCase):
    """Test direct method execution on ApprovalServiceRunner."""

    def setUp(self):
        self.storage = InMemoryApprovalStorage()
        # RBAC with authorized operator and read-only observer
        self.auth_policy = ConfigurableAuthorizationPolicy(
            role_permissions={
                "SECURITY_SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
                "READ_ONLY_OBSERVER": RolePermission(can_approve=False, can_reject=False),
            },
            default_allow=False,
        )
        self.service = ApprovalService(storage=self.storage, auth_policy=self.auth_policy)
        self.runner = ApprovalServiceRunner(service=self.service)

    def test_ingest_domain_alerts_bare_list(self):
        """Runner ingests bare list from Module 3 and returns valid Recommendation envelope."""
        alerts = [_make_sample_domain_alert("ALT-M3-01"), _make_sample_domain_alert("ALT-M3-02")]
        rec_env = self.runner.ingest_domain_alerts(alerts)

        self.assertIsInstance(rec_env, EventEnvelope)
        self.assertEqual(rec_env.message_type, "Recommendation")
        self.assertEqual(rec_env.payload["status"], "Pending Review")
        self.assertIn(rec_env.payload["proposed_task"], ["inspect area", "verify equipment", "request another observation", "dismiss alert"])
        self.assertEqual(len(rec_env.payload["alert_ids"]), 2)

    def test_ingest_domain_alerts_malformed_rejection(self):
        """Malformed alert elements must be rejected with ValueError."""
        with self.assertRaises(ValueError):
            self.runner.ingest_domain_alerts([{"invalid_field": 123}])

    def test_submit_approval_decision_and_replay_protection(self):
        """Valid decision transitions recommendation; duplicate decision is audited as Rejected."""
        alert = _make_sample_domain_alert("ALT-DEC-01")
        rec_env = self.runner.ingest_domain_alerts([alert])
        rec_id = rec_env.payload["recommendation_id"]
        ev_hash = rec_env.payload["evidence_hash"]

        decision_id = f"DEC-{uuid.uuid4()}"
        decision = {
            "decision_id": decision_id,
            "recommendation_id": rec_id,
            "operator_id": "OP-42",
            "role": "SECURITY_SUPERVISOR",
            "decision": "APPROVED",
            "reason": "Threat verified on secondary feed; proceed with area inspection.",
            "evidence_hash": ev_hash,
            "signed_at": "2026-11-01T10:30:00Z",
        }

        # 1. First submission succeeds and produces Approved status
        status_env1 = self.runner.submit_approval_decision(decision)
        self.assertEqual(status_env1.message_type, "DecisionStatus")
        self.assertEqual(status_env1.payload["status"], "Approved")

        # 2. Replay attempt with same decision_id is caught and produces Rejected status
        status_env2 = self.runner.submit_approval_decision(decision)
        self.assertEqual(status_env2.message_type, "DecisionStatus")
        self.assertEqual(status_env2.payload["status"], "Rejected")
        self.assertIn("already been processed", status_env2.payload["reason"])

    def test_unauthorized_role_rejected(self):
        """Decision submitted by unauthorized role produces Rejected DecisionStatus."""
        alert = _make_sample_domain_alert("ALT-AUTH-01")
        rec_env = self.runner.ingest_domain_alerts([alert])
        rec_id = rec_env.payload["recommendation_id"]
        ev_hash = rec_env.payload["evidence_hash"]

        decision = {
            "decision_id": f"DEC-{uuid.uuid4()}",
            "recommendation_id": rec_id,
            "operator_id": "OBSERVER-01",
            "role": "READ_ONLY_OBSERVER",
            "decision": "APPROVED",
            "reason": "Looks good.",
            "evidence_hash": ev_hash,
            "signed_at": "2026-11-01T10:30:00Z",
        }

        status_env = self.runner.submit_approval_decision(decision)
        self.assertEqual(status_env.payload["status"], "Rejected")
        self.assertIn("authorization failed", status_env.payload["reason"])

    def test_non_execution_invariant_verified(self):
        """Approval service runner produces proposal and decision state but never executes operational action."""
        alert = _make_sample_domain_alert("ALT-SAFE-01")
        rec_env = self.runner.ingest_domain_alerts([alert])
        self.assertEqual(rec_env.payload["status"], "Pending Review")

        # Confirm no operational execution hooks exist
        self.assertFalse(hasattr(self.runner, "execute_action"))
        self.assertFalse(hasattr(self.runner, "dispatch_actuation"))
        self.assertFalse(hasattr(self.service, "execute_recommendation"))

    def test_cop_query(self):
        """COP returns complete operational picture."""
        alert = _make_sample_domain_alert("ALT-COP-01")
        self.runner.ingest_domain_alerts([alert])

        cop = self.runner.get_cop()
        self.assertEqual(cop.system_status, "OPERATIONAL")
        self.assertEqual(len(cop.active_alerts), 1)
        self.assertEqual(len(cop.pending_recommendations), 1)
        self.assertIn("RESTRICTED_ZONE_ALPHA", cop.zones)

    def test_poll_and_ingest_omitted_filter_defaults_to_active(self):
        """AUDIT-M4-07: poll_and_ingest without filter defaults to ACTIVE filter."""
        mock_client = MagicMock(spec=Module3RestClient)
        mock_client.fetch_alerts.return_value = [_make_sample_domain_alert("ALT-POLL-DEF-01")]
        runner = ApprovalServiceRunner(service=self.service, module3_client=mock_client)

        envelopes = runner.poll_and_ingest()
        mock_client.fetch_alerts.assert_called_once_with(status_filter="ACTIVE")
        self.assertEqual(len(envelopes), 1)
        self.assertEqual(envelopes[0].message_type, "Recommendation")
        self.assertEqual(envelopes[0].payload["alert_ids"], ["ALT-POLL-DEF-01"])

    def test_poll_and_ingest_explicit_none_filter_defaults_to_active(self):
        """AUDIT-M4-07: poll_and_ingest with status_filter=None defaults to ACTIVE."""
        mock_client = MagicMock(spec=Module3RestClient)
        mock_client.fetch_alerts.return_value = [_make_sample_domain_alert("ALT-POLL-NONE-01")]
        runner = ApprovalServiceRunner(service=self.service, module3_client=mock_client)

        envelopes = runner.poll_and_ingest(status_filter=None)
        mock_client.fetch_alerts.assert_called_once_with(status_filter="ACTIVE")
        self.assertEqual(len(envelopes), 1)
        self.assertEqual(envelopes[0].payload["alert_ids"], ["ALT-POLL-NONE-01"])

    def test_poll_and_ingest_explicit_filter_preserved(self):
        """AUDIT-M4-07: poll_and_ingest preserves any explicitly supplied status filter."""
        mock_client = MagicMock(spec=Module3RestClient)
        mock_client.fetch_alerts.return_value = []
        runner = ApprovalServiceRunner(service=self.service, module3_client=mock_client)

        runner.poll_and_ingest(status_filter="DOWNGRADED")
        mock_client.fetch_alerts.assert_called_once_with(status_filter="DOWNGRADED")

        mock_client.fetch_alerts.reset_mock()
        runner.poll_and_ingest(status_filter="CUSTOM_STATE")
        mock_client.fetch_alerts.assert_called_once_with(status_filter="CUSTOM_STATE")

    def test_poll_and_ingest_empty_response_handled_correctly(self):
        """AUDIT-M4-07: poll_and_ingest returns empty list when no alerts returned."""
        mock_client = MagicMock(spec=Module3RestClient)
        mock_client.fetch_alerts.return_value = []
        runner = ApprovalServiceRunner(service=self.service, module3_client=mock_client)

        envelopes = runner.poll_and_ingest()
        mock_client.fetch_alerts.assert_called_once_with(status_filter="ACTIVE")
        self.assertEqual(envelopes, [])

    def test_direct_submission_inactive_alert_rejected(self):
        """AUDIT-M4-07: Direct submission of inactive alerts is strictly rejected with ValueError."""
        for inactive_status in ["EXPIRED", "SUPERSEDED", "INVALIDATED", "expired"]:
            bad_alert = _make_sample_domain_alert(f"ALT-INACT-{inactive_status}")
            bad_alert["status"] = inactive_status
            with self.assertRaises(ValueError) as ctx:
                self.runner.ingest_domain_alerts([bad_alert])
            self.assertIn("Cannot process inactive upstream alert", str(ctx.exception))

    def test_direct_submission_composite_batch_with_inactive_alert_not_silently_discarded(self):
        """AUDIT-M4-07: Direct composite batch containing inactive alert fails validation completely (no silent discard)."""
        active_alert = _make_sample_domain_alert("ALT-COMPOSITE-ACTIVE")
        expired_alert = _make_sample_domain_alert("ALT-COMPOSITE-EXPIRED")
        expired_alert["status"] = "EXPIRED"

        # Module 4 must fail fast on the composite batch, rather than silently dropping expired_alert
        with self.assertRaises(ValueError) as ctx:
            self.runner.ingest_domain_alerts([active_alert, expired_alert])
        self.assertIn("Cannot process inactive upstream alert", str(ctx.exception))


class TestApprovalHttpServer(unittest.TestCase):
    """End-to-end integration tests over local HTTP loopback."""

    @classmethod
    def setUpClass(cls):
        cls.port = _get_free_port()
        cls.storage = InMemoryApprovalStorage()
        cls.auth_policy = ConfigurableAuthorizationPolicy(
            role_permissions={
                "SECURITY_SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
            },
            default_allow=False,
        )
        cls.service = ApprovalService(storage=cls.storage, auth_policy=cls.auth_policy)
        cls.runner = ApprovalServiceRunner(service=cls.service)
        cls.server = ApprovalHttpServer(cls.runner, host="127.0.0.1", port=cls.port)
        cls.server.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def _http_get(self, endpoint: str) -> tuple[int, dict]:
        url = f"{self.base_url}{endpoint}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return resp.status, data
        except urllib.error.HTTPError as err:
            err_data = json.loads(err.read().decode("utf-8"))
            return err.code, err_data

    def _http_post(self, endpoint: str, payload: Any) -> tuple[int, dict]:
        url = f"{self.base_url}{endpoint}"
        data_bytes = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data_bytes,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return resp.status, data
        except urllib.error.HTTPError as err:
            err_data = json.loads(err.read().decode("utf-8"))
            return err.code, err_data

    def test_get_health_endpoint(self):
        """GET /health returns 200 with valid ServiceHealth payload."""
        code, data = self._http_get("/health")
        self.assertEqual(code, 200)
        self.assertEqual(data["service_id"], "module-4-approval-service")
        self.assertEqual(data["state"], "HEALTHY")
        self.assertEqual(data["version"], "1.0.0")

    def test_get_cop_endpoint(self):
        """GET /cop returns 200 with operational snapshot."""
        code, data = self._http_get("/cop")
        self.assertEqual(code, 200)
        self.assertEqual(data["system_status"], "OPERATIONAL")
        self.assertIn("counts", data)

    def test_get_cop_envelope_endpoint(self):
        """GET /cop/envelope returns 200 wrapped in EventEnvelope."""
        code, data = self._http_get("/cop/envelope")
        self.assertEqual(code, 200)
        self.assertEqual(data["message_type"], "CentralOperationalPicture")
        self.assertEqual(data["schema_version"], "1.0.0")

    def test_post_alerts_domain_success_and_query(self):
        """POST /alerts/domain ingests bare list and returns Recommendation envelope."""
        alerts = [_make_sample_domain_alert("ALT-HTTP-01")]
        code, data = self._http_post("/alerts/domain", alerts)
        self.assertEqual(code, 200)
        self.assertEqual(data["message_type"], "Recommendation")
        rec_id = data["payload"]["recommendation_id"]
        ev_hash = data["payload"]["evidence_hash"]

        # Verify query GET /recommendations
        code, recs = self._http_get("/recommendations")
        self.assertEqual(code, 200)
        self.assertTrue(any(r["recommendation_id"] == rec_id for r in recs))

        # Verify query GET /recommendations/{id}
        code, single_rec = self._http_get(f"/recommendations/{rec_id}")
        self.assertEqual(code, 200)
        self.assertEqual(single_rec["recommendation_id"], rec_id)
        self.assertIn("evidence_lineage", single_rec)

        # Test decision submission via POST /decisions
        decision = {
            "decision_id": f"DEC-HTTP-{uuid.uuid4()}",
            "recommendation_id": rec_id,
            "operator_id": "OP-SEC-01",
            "role": "SECURITY_SUPERVISOR",
            "decision": "APPROVED",
            "reason": "Authorized inspection dispatched to team.",
            "evidence_hash": ev_hash,
            "signed_at": "2026-11-01T11:00:00Z",
        }
        code, status_resp = self._http_post("/decisions", decision)
        self.assertEqual(code, 200)
        self.assertEqual(status_resp["message_type"], "DecisionStatus")
        self.assertEqual(status_resp["payload"]["status"], "Approved")

        # Test duplicate decision rejection returns 200 DecisionStatus with status="Rejected"
        code, dup_resp = self._http_post("/decisions", decision)
        self.assertEqual(code, 200)
        self.assertEqual(dup_resp["payload"]["status"], "Rejected")
        self.assertIn("already been processed", dup_resp["payload"]["reason"])

    def test_post_alerts_domain_malformed_returns_400(self):
        """POST /alerts/domain with malformed data returns 400."""
        code, err = self._http_post("/alerts/domain", [{"bad_payload": True}])
        self.assertEqual(code, 400)
        self.assertIn("error", err)

    def test_post_poll_module3_unreachable_returns_502(self):
        """POST /poll/module3 returns 502 when Module 3 is not listening."""
        with patch.object(self.runner.module3_client, "fetch_alerts", side_effect=ConnectionError("upstream connection failed")):
            code, err = self._http_post("/poll/module3", {})
            self.assertEqual(code, 502)
            self.assertIn("upstream connection failed", err["error"])

    def test_post_poll_module3_default_active_filter_and_mock(self):
        """AUDIT-M4-07: POST /poll/module3 defaults to ACTIVE filter and ingests returned alerts."""
        sample = _make_sample_domain_alert("ALT-HTTP-POLL-01")
        with patch.object(self.runner.module3_client, "fetch_alerts", return_value=[sample]) as mock_fetch:
            code, data = self._http_post("/poll/module3", {})
            self.assertEqual(code, 200)
            mock_fetch.assert_called_once_with(status_filter="ACTIVE")
            self.assertEqual(data["status"], "success")
            self.assertEqual(data["recommendations_generated"], 1)

    def test_post_poll_module3_explicit_filter_passed_through(self):
        """AUDIT-M4-07: POST /poll/module3 preserves explicitly passed status_filter."""
        with patch.object(self.runner.module3_client, "fetch_alerts", return_value=[]) as mock_fetch:
            code, data = self._http_post("/poll/module3", {"status_filter": "DOWNGRADED"})
            self.assertEqual(code, 200)
            mock_fetch.assert_called_once_with(status_filter="DOWNGRADED")
            self.assertEqual(data["recommendations_generated"], 0)

    def test_post_decision_missing_decision_id_returns_400(self):
        """POST /decisions missing decision_id returns HTTP 400 without leaking stack traces."""
        alerts = [_make_sample_domain_alert("ALT-MISS-DEC-01")]
        code, data = self._http_post("/alerts/domain", alerts)
        self.assertEqual(code, 200)
        rec_id = data["payload"]["recommendation_id"]
        ev_hash = data["payload"]["evidence_hash"]

        payload = {
            # "decision_id" is intentionally omitted
            "recommendation_id": rec_id,
            "operator_id": "OP-SEC-01",
            "role": "SECURITY_SUPERVISOR",
            "decision": "APPROVED",
            "reason": "Missing decision_id test.",
            "evidence_hash": ev_hash,
            "signed_at": "2026-11-01T11:00:00Z",
        }
        code, err = self._http_post("/decisions", payload)
        self.assertEqual(code, 400)
        self.assertIn("error", err)
        self.assertIn("decision_id", err["error"])
        self.assertNotIn("Traceback", err["error"])

    def test_post_decision_missing_recommendation_id_returns_400(self):
        """POST /decisions missing recommendation_id returns HTTP 400."""
        payload = {
            "decision_id": f"DEC-MISS-REC-{uuid.uuid4()}",
            # "recommendation_id" is intentionally omitted
            "operator_id": "OP-SEC-01",
            "role": "SECURITY_SUPERVISOR",
            "decision": "APPROVED",
            "reason": "Missing recommendation_id test.",
            "evidence_hash": "a" * 64,
            "signed_at": "2026-11-01T11:00:00Z",
        }
        code, err = self._http_post("/decisions", payload)
        self.assertEqual(code, 400)
        self.assertIn("error", err)
        self.assertIn("recommendation_id", err["error"])
        self.assertNotIn("Traceback", err["error"])

    def test_post_decision_missing_multiple_fields_returns_400(self):
        """POST /decisions with multiple missing fields or empty dict returns HTTP 400."""
        code, err = self._http_post("/decisions", {})
        self.assertEqual(code, 400)
        self.assertIn("error", err)
        self.assertNotIn("Traceback", err["error"])

        code2, err2 = self._http_post("/decisions", {"arbitrary_key": "some_value"})
        self.assertEqual(code2, 400)
        self.assertIn("error", err2)
        self.assertNotIn("Traceback", err2["error"])

    def test_post_decision_valid_rejection_workflow(self):
        """POST /decisions with valid rejection decision succeeds and returns DecisionStatus Rejected."""
        alerts = [_make_sample_domain_alert("ALT-REJ-01")]
        code, data = self._http_post("/alerts/domain", alerts)
        self.assertEqual(code, 200)
        rec_id = data["payload"]["recommendation_id"]
        ev_hash = data["payload"]["evidence_hash"]

        decision = {
            "decision_id": f"DEC-REJ-{uuid.uuid4()}",
            "recommendation_id": rec_id,
            "operator_id": "OP-SEC-01",
            "role": "SECURITY_SUPERVISOR",
            "decision": "REJECTED",
            "reason": "Dismissed after manual camera inspection confirmed false positive.",
            "evidence_hash": ev_hash,
            "signed_at": "2026-11-01T11:00:00Z",
        }
        code, resp = self._http_post("/decisions", decision)
        self.assertEqual(code, 200)
        self.assertEqual(resp["message_type"], "DecisionStatus")
        self.assertEqual(resp["payload"]["status"], "Rejected")

    def test_post_decision_replay_protection_comprehensive(self):
        """Resubmitting an identical decision returns DecisionStatus with status=Rejected and replay note."""
        alerts = [_make_sample_domain_alert("ALT-REPLAY-01")]
        code, data = self._http_post("/alerts/domain", alerts)
        self.assertEqual(code, 200)
        rec_id = data["payload"]["recommendation_id"]
        ev_hash = data["payload"]["evidence_hash"]

        decision_id = f"DEC-REPLAY-{uuid.uuid4()}"
        decision = {
            "decision_id": decision_id,
            "recommendation_id": rec_id,
            "operator_id": "OP-SEC-01",
            "role": "SECURITY_SUPERVISOR",
            "decision": "APPROVED",
            "reason": "Authorized inspection dispatched.",
            "evidence_hash": ev_hash,
            "signed_at": "2026-11-01T11:00:00Z",
        }
        # First submission succeeds
        code1, resp1 = self._http_post("/decisions", decision)
        self.assertEqual(code1, 200)
        self.assertEqual(resp1["payload"]["status"], "Approved")

        # Duplicate submission is audited and returns Rejected
        code2, resp2 = self._http_post("/decisions", decision)
        self.assertEqual(code2, 200)
        self.assertEqual(resp2["payload"]["status"], "Rejected")
        self.assertIn("already been processed", resp2["payload"]["reason"])


if __name__ == "__main__":
    unittest.main()

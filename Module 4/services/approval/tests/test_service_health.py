"""Tests for GAP-M4-03: ServiceHealth contract and ApprovalService health reporting.

Module 4 — Central AI & Human Approval Service.
"""

from __future__ import annotations

import json
import unittest
import uuid
from pathlib import Path

import jsonschema

from services.approval.contracts import (
    EventEnvelope,
    ServiceHealth,
    ServiceHealthState,
)
from services.approval.service import ApprovalService
from services.approval.storage import InMemoryApprovalStorage


class TestServiceHealth(unittest.TestCase):
    """Verify ServiceHealth model, schema conformance, and non-mutating reporting."""

    @classmethod
    def setUpClass(cls):
        # Dynamically locate canonical Module 3 JSON schema relative to repository root
        current_file = Path(__file__).resolve()
        candidates = [
            current_file.parents[4] / "Module-3" / "contracts" / "service_health.schema.json",
            current_file.parents[3].parent / "Module-3" / "contracts" / "service_health.schema.json",
            current_file.parents[4] / "IBM-project" / "Module-3" / "contracts" / "service_health.schema.json",
        ]
        schema_path = next((p for p in candidates if p.is_file()), None)
        if schema_path is None:
            raise FileNotFoundError(
                f"Could not locate service_health.schema.json in candidates: {candidates}"
            )
        with open(schema_path, "r", encoding="utf-8") as f:
            cls.canonical_schema = json.load(f)

    def setUp(self):
        self.storage = InMemoryApprovalStorage()
        self.service = ApprovalService(storage=self.storage)

    def test_service_health_dataclass_schema_conformance(self):
        """ServiceHealth.to_dict() must strictly validate against canonical service_health.schema.json."""
        health = ServiceHealth(
            event_id=str(uuid.uuid4()),
            service_id="module-4-approval-service",
            state=ServiceHealthState.HEALTHY.value,
            version="1.0.0",
            checked_at="2026-11-01T12:00:00.000000Z",
            details={
                "quarantined": False,
                "uptime_seconds": 150.5,
                "recommendations_count": 0,
            },
        )
        health_dict = health.to_dict()

        # Validate against schema
        jsonschema.validate(instance=health_dict, schema=self.canonical_schema)
        self.assertEqual(health_dict["service_id"], "module-4-approval-service")
        self.assertEqual(health_dict["state"], "HEALTHY")
        self.assertEqual(health_dict["version"], "1.0.0")

    def test_service_health_roundtrip_serialization(self):
        """Verify from_dict and to_dict roundtrip fidelity."""
        original = ServiceHealth(
            event_id=str(uuid.uuid4()),
            service_id="module-4-approval-service",
            state="HEALTHY",
            version="1.0.0",
            checked_at="2026-11-01T12:00:00Z",
            details={"storage_backend": "SQLiteApprovalStorage"},
        )
        data = original.to_dict()
        reconstructed = ServiceHealth.from_dict(data)

        self.assertEqual(original.event_id, reconstructed.event_id)
        self.assertEqual(original.service_id, reconstructed.service_id)
        self.assertEqual(original.state, reconstructed.state)
        self.assertEqual(original.version, reconstructed.version)
        self.assertEqual(original.details, reconstructed.details)

    def test_service_health_envelope_wrapping(self):
        """to_envelope() must wrap ServiceHealth in standard EventEnvelope."""
        health = ServiceHealth(
            event_id=str(uuid.uuid4()),
            service_id="module-4-approval-service",
            state="HEALTHY",
            version="1.0.0",
            checked_at="2026-11-01T12:00:00Z",
            details={"operational": True},
        )
        env = health.to_envelope(run_id="RUN-TEST-001")
        self.assertIsInstance(env, EventEnvelope)
        self.assertEqual(env.message_type, "ServiceHealth")
        self.assertEqual(env.producer, "module-4-approval-service")
        self.assertEqual(env.run_id, "RUN-TEST-001")
        self.assertEqual(env.payload["state"], "HEALTHY")

    def test_get_service_health_operational(self):
        """ApprovalService.get_service_health() reports HEALTHY with valid uptime and producer."""
        health = self.service.get_service_health()
        self.assertIsInstance(health, ServiceHealth)
        self.assertEqual(health.service_id, "module-4-approval-service")
        self.assertEqual(health.state, "HEALTHY")
        self.assertEqual(health.version, "1.0.0")
        self.assertGreaterEqual(health.details["uptime_seconds"], 0.0)
        self.assertEqual(health.details["quarantined"], False)
        self.assertEqual(health.details["non_execution_policy"], "STRICTLY_ENFORCED")

        # Must conform to canonical schema
        jsonschema.validate(instance=health.to_dict(), schema=self.canonical_schema)

    def test_get_service_health_quarantined_reporting(self):
        """Quarantined service reports UNHEALTHY state with quarantine reason."""
        self.service.is_quarantined = True
        self.service.quarantine_reason = "Audit ledger cryptographic integrity violated."

        health = self.service.get_service_health()
        self.assertEqual(health.state, "UNHEALTHY")
        self.assertEqual(health.details["quarantined"], True)
        self.assertIn("cryptographic integrity", health.details["quarantine_reason"])

        # Must conform to canonical schema
        jsonschema.validate(instance=health.to_dict(), schema=self.canonical_schema)

    def test_get_service_health_does_not_mutate_state(self):
        """Calling get_service_health() must be strictly read-only and never mutate approval/audit state."""
        initial_recs_count = len(self.service._recommendations)
        initial_approvals_count = len(self.service._approvals)
        initial_audit_len = len(self.service.audit_ledger.entries)

        # Call health multiple times
        for _ in range(5):
            _ = self.service.get_service_health()

        self.assertEqual(len(self.service._recommendations), initial_recs_count)
        self.assertEqual(len(self.service._approvals), initial_approvals_count)
        self.assertEqual(len(self.service.audit_ledger.entries), initial_audit_len)


if __name__ == "__main__":
    unittest.main()

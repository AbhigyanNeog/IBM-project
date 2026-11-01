"""Tests for Central Operational Picture (COP) in Module 4.

Verifies:
1. Empty database snapshot (returns valid structure, zero counts, OPERATIONAL).
2. Active alert retrieval (excludes expired, downgraded, superseded alerts).
3. Standalone alert retrieval (alerts retained even if not bound to recommendation).
4. Zone grouping (alerts and recommendations grouped by zone and unassigned zone).
5. Correct risk ordering (CRITICAL > HIGH > MEDIUM > LOW, and UNKNOWN).
6. Evidence lineage (constituent alert hashes, events, intact verification).
7. Missing and contradicting evidence (flags correctly raised).
8. Approval and audit binding (decision view linked with audit ref).
9. Invalidation history (preserved prior approval, old/new hashes, reasons).
10. Rejected and expired records (visible in respective collections).
11. Superseded and downgraded alerts (visible in historic alerts).
12. Query-time expiration (injectable reference time without DB mutation).
13. Deep immutability (tuple immutability, MappingProxyType mutation raises TypeError).
14. Read-only database invariance (queries do not change DB rows or audit ledger).
15. In-memory storage compatibility (runs identically with InMemoryApprovalStorage).
16. SQLite storage compatibility (runs identically with SQLiteApprovalStorage).
17. Audit quarantine reporting (QUARANTINED status and errors exposed).
18. Full regression verification across all views and serialization.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType

from services.approval.audit import (
    AuditEntry,
    AuditIntegrityError,
    AuditLedger,
)
from services.approval.auth import ConfigurableAuthorizationPolicy
from services.approval.contracts import (
    ApprovalDecision,
    DecisionType,
    DomainAlert,
    EventEnvelope,
    Recommendation,
    RecommendationStatus,
)
from services.approval.cop import (
    CentralOperationalPicture,
    CentralOperationalPictureService,
    EvidenceLineageView,
    OperationalAlertView,
    OperationalRecommendationView,
    ZoneOperationalSummary,
)
from services.approval.evidence import compute_evidence_hash
from services.approval.service import ApprovalService
from services.approval.storage import (
    InMemoryApprovalStorage,
    SQLiteApprovalStorage,
)


class TestCentralOperationalPicture(unittest.TestCase):
    """Comprehensive test suite for the Central Operational Picture."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_cop.db"
        self.sqlite_storage = SQLiteApprovalStorage(self.db_path)
        self.in_memory_storage = InMemoryApprovalStorage()

        # Synthetic alert fixtures
        self.alert_alpha = DomainAlert(
            alert_id="ALT-ZONE-A-01",
            supporting_event_ids=["EVT-01", "EVT-02"],
            risk_level="HIGH",
            confidence=0.88,
            explanation="Cooling pressure variance in Zone Alpha.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            zone="ZONE_ALPHA",
            risk_score=0.85,
            primary_class="COOLING_FAULT",
            participating_sources=["SENSOR-A1", "SENSOR-A2"],
            created_at="2026-09-24T12:00:00Z",
            status="ACTIVE",
        )
        self.alert_beta = DomainAlert(
            alert_id="ALT-ZONE-B-01",
            supporting_event_ids=["EVT-10"],
            contradicting_event_ids=["EVT-11"],
            risk_level="CRITICAL",
            confidence=0.96,
            explanation="Thermal runaway detected in Zone Beta.",
            missing_evidence=["SECONDARY_HEAT_FLUX"],
            valid_until="2026-12-31T23:59:59Z",
            zone="ZONE_BETA",
            risk_score=0.98,
            primary_class="THERMAL_FAULT",
            participating_sources=["SENSOR-B1"],
            created_at="2026-09-24T12:05:00Z",
            status="ACTIVE",
        )
        self.alert_unassigned = DomainAlert(
            alert_id="ALT-UNASSIGNED-01",
            supporting_event_ids=["EVT-20"],
            risk_level="LOW",
            confidence=0.50,
            explanation="Minor ambient vibration without designated zone.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            zone=None,
            risk_score=0.25,
            primary_class="VIBRATION",
            participating_sources=["SENSOR-GENERIC"],
            created_at="2026-09-24T12:10:00Z",
            status="ACTIVE",
        )

    def tearDown(self) -> None:
        self.sqlite_storage.close()
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    # 1. Empty database snapshot
    def test_empty_database_snapshot(self) -> None:
        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        self.assertEqual(cop.system_status, "OPERATIONAL")
        self.assertTrue(cop.audit_ledger_valid)
        self.assertEqual(len(cop.quarantine_errors), 0)
        self.assertEqual(len(cop.active_alerts), 0)
        self.assertEqual(len(cop.pending_recommendations), 0)
        self.assertEqual(len(cop.approved_recommendations), 0)
        self.assertEqual(len(cop.rejected_recommendations), 0)
        self.assertEqual(len(cop.zones), 0)
        self.assertEqual(cop.counts["total_alerts"], 0)
        self.assertEqual(cop.counts["active_alerts"], 0)

    # 2. Active alert retrieval
    def test_active_alert_retrieval(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        active_alerts = cop_service.get_active_alerts()
        self.assertEqual(len(active_alerts), 1)
        self.assertEqual(active_alerts[0].alert_id, "ALT-ZONE-A-01")
        self.assertEqual(active_alerts[0].zone, "ZONE_ALPHA")
        self.assertEqual(active_alerts[0].risk_level, "HIGH")
        self.assertFalse(active_alerts[0].is_expired)

    # 3. Standalone alert retrieval
    def test_standalone_alert_retrieval(self) -> None:
        # Save standalone alert directly without recommendation
        self.sqlite_storage.save_domain_alert(self.alert_unassigned, "2026-09-24T12:00:00Z")
        self.in_memory_storage.save_domain_alert(self.alert_unassigned, "2026-09-24T12:00:00Z")

        # Verify on SQLite
        cop_sqlite = CentralOperationalPictureService(self.sqlite_storage).get_operational_picture()
        self.assertEqual(cop_sqlite.counts["total_alerts"], 1)
        self.assertIn("UNASSIGNED_ZONE", cop_sqlite.zones)
        self.assertEqual(cop_sqlite.zones["UNASSIGNED_ZONE"].alert_ids, ("ALT-UNASSIGNED-01",))

        # Verify on InMemory
        cop_inmem = CentralOperationalPictureService(self.in_memory_storage).get_operational_picture()
        self.assertEqual(cop_inmem.counts["total_alerts"], 1)
        self.assertIn("UNASSIGNED_ZONE", cop_inmem.zones)
        self.assertEqual(cop_inmem.zones["UNASSIGNED_ZONE"].alert_ids, ("ALT-UNASSIGNED-01",))

    # 4. Zone grouping
    def test_zone_grouping(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        # Alert Alpha in Zone Alpha
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-A",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        # Alert Beta in Zone Beta
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-B",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:05:00Z",
                correlation_id="C-02",
                causation_id="ROOT",
                payload=self.alert_beta.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        self.assertIn("ZONE_ALPHA", cop.zones)
        self.assertIn("ZONE_BETA", cop.zones)
        self.assertEqual(cop.zones["ZONE_ALPHA"].active_alert_count, 1)
        self.assertEqual(cop.zones["ZONE_BETA"].active_alert_count, 1)

    # 5. Correct risk ordering (CRITICAL > HIGH > MEDIUM > LOW)
    def test_correct_risk_ordering(self) -> None:
        # Create multiple alerts in same zone with differing risk levels
        alert_med = DomainAlert(
            alert_id="ALT-MED-01",
            supporting_event_ids=["EVT-M"],
            risk_level="MEDIUM",
            confidence=0.70,
            explanation="Medium risk in Zone X.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            zone="ZONE_X",
        )
        alert_crit = DomainAlert(
            alert_id="ALT-CRIT-01",
            supporting_event_ids=["EVT-C"],
            risk_level="CRITICAL",
            confidence=0.95,
            explanation="Critical risk in Zone X.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            zone="ZONE_X",
        )
        self.sqlite_storage.save_domain_alert(alert_med, "2026-09-24T12:00:00Z")
        self.sqlite_storage.save_domain_alert(alert_crit, "2026-09-24T12:00:00Z")

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        zone_x = cop_service.get_zone_summaries()["ZONE_X"]

        # If alphabetical: 'MEDIUM' > 'CRITICAL' because 'M' > 'C' (which is WRONG)
        # Authoritative ranking: CRITICAL (4) > MEDIUM (2)
        self.assertEqual(zone_x.max_risk_level, "CRITICAL")

    # 6. Evidence lineage
    def test_evidence_lineage(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        lineage = cop_service.get_evidence_lineage(rec_id)

        self.assertIsNotNone(lineage)
        self.assertEqual(lineage.recommendation_id, rec_id)
        self.assertTrue(lineage.lineage_intact)
        self.assertIn("SENSOR-A1", lineage.participating_sources)
        self.assertIn("EVT-01", lineage.supporting_events)
        self.assertEqual(len(lineage.constituent_alerts), 1)

    # 7. Missing and contradicting evidence
    def test_missing_and_contradicting_evidence(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-BETA",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:05:00Z",
                correlation_id="C-02",
                causation_id="ROOT",
                payload=self.alert_beta.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()
        alert_view = next(a for a in cop.active_alerts if a.alert_id == "ALT-ZONE-B-01")

        self.assertTrue(alert_view.has_contradicting_evidence)
        self.assertTrue(alert_view.has_missing_evidence)
        self.assertEqual(alert_view.contradicting_event_ids, ("EVT-11",))
        self.assertEqual(alert_view.missing_evidence, ("SECONDARY_HEAT_FLUX",))

    # 8. Approval and audit binding
    def test_approval_and_audit_binding(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]

        # Human operator approval
        service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-1",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-5",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="C-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-BIND-001",
                    "recommendation_id": rec_id,
                    "evidence_hash": rec_env.payload["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Calibration verified.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        self.assertEqual(len(cop.approved_recommendations), 1)
        rec_view = cop.approved_recommendations[0]
        self.assertEqual(rec_view.status, RecommendationStatus.APPROVED.value)
        self.assertIsNotNone(rec_view.approval_decision)
        self.assertEqual(rec_view.approval_decision.decision_id, "DEC-BIND-001")
        self.assertEqual(rec_view.approval_decision.operator_id, "OPR-SARAH")
        self.assertTrue(rec_view.approval_decision.audit_ref.startswith("sha256:"))

    # 9. Invalidation history
    def test_invalidation_history(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]

        # Approve
        service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-1",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-5",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="C-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-INV-TEST",
                    "recommendation_id": rec_id,
                    "evidence_hash": rec_env.payload["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "First approval.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        # Invalidate via altered telemetry
        altered = DomainAlert(
            alert_id=self.alert_alpha.alert_id,
            supporting_event_ids=["EVT-999"],
            risk_level="CRITICAL",
            confidence=0.99,
            explanation="Thermal leak escalating.",
            missing_evidence=[],
            valid_until=self.alert_alpha.valid_until,
            zone="ZONE_ALPHA",
        )
        service.check_and_apply_invalidation(rec_id, current_alerts=[altered])

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        self.assertEqual(len(cop.invalidated_recommendations), 1)
        rec_view = cop.invalidated_recommendations[0]
        self.assertEqual(rec_view.status, RecommendationStatus.INVALIDATED.value)
        self.assertEqual(rec_view.invalidation_count, 1)
        self.assertIsNotNone(rec_view.last_invalidation)
        self.assertIn("Evidence changed", rec_view.last_invalidation.invalidation_reason)
        self.assertEqual(rec_view.last_invalidation.previous_operator_id, "OPR-SARAH")

    # 10. Rejected and expired records
    def test_rejected_and_expired_records(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]

        # Reject recommendation
        service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-REJ",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-5",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="C-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-REJ-001",
                    "recommendation_id": rec_id,
                    "evidence_hash": rec_env.payload["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.REJECTED.value,
                    "reason": "Sensor false positive verified.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        self.assertEqual(len(cop.rejected_recommendations), 1)
        self.assertEqual(cop.rejected_recommendations[0].status, RecommendationStatus.REJECTED.value)

    # 11. Superseded and downgraded alerts
    def test_superseded_and_downgraded_alerts(self) -> None:
        alert_super = DomainAlert(
            alert_id="ALT-SUPER-01",
            supporting_event_ids=["EVT-S"],
            risk_level="LOW",
            confidence=0.40,
            explanation="Old alert replaced by newer fusion run.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            status="SUPERSEDED",
        )
        alert_down = DomainAlert(
            alert_id="ALT-DOWN-01",
            supporting_event_ids=["EVT-D"],
            risk_level="LOW",
            confidence=0.40,
            explanation="Risk downgraded by operator.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            status="DOWNGRADED",
        )
        self.sqlite_storage.save_domain_alert(alert_super, "2026-09-24T12:00:00Z")
        self.sqlite_storage.save_domain_alert(alert_down, "2026-09-24T12:00:00Z")

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        self.assertEqual(len(cop.active_alerts), 0)
        self.assertEqual(len(cop.historic_alerts), 2)
        historic_statuses = {a.status for a in cop.historic_alerts}
        self.assertIn("SUPERSEDED", historic_statuses)
        self.assertIn("DOWNGRADED", historic_statuses)

    # 12. Query-time expiration
    def test_query_time_expiration(self) -> None:
        alert_exp = DomainAlert(
            alert_id="ALT-EXP-TEST",
            supporting_event_ids=["EVT-EXP"],
            risk_level="HIGH",
            confidence=0.85,
            explanation="Will expire at end of 2026.",
            missing_evidence=[],
            valid_until="2026-12-31T23:59:59Z",
            status="ACTIVE",
        )
        self.sqlite_storage.save_domain_alert(alert_exp, "2026-09-24T12:00:00Z")

        cop_service = CentralOperationalPictureService(self.sqlite_storage)

        # Query in 2026 -> Active, not expired
        cop_2026 = cop_service.get_operational_picture(reference_time_iso="2026-10-01T00:00:00Z")
        self.assertEqual(len(cop_2026.active_alerts), 1)
        self.assertFalse(cop_2026.active_alerts[0].is_expired)

        # Query in 2027 -> Expired, moved to historic
        cop_2027 = cop_service.get_operational_picture(reference_time_iso="2027-01-01T00:00:00Z")
        self.assertEqual(len(cop_2027.active_alerts), 0)
        self.assertEqual(len(cop_2027.historic_alerts), 1)
        self.assertTrue(cop_2027.historic_alerts[0].is_expired)

        # Verify underlying database status remains unchanged (ACTIVE)
        db_alert = self.sqlite_storage.get_domain_alert("ALT-EXP-TEST")
        self.assertEqual(db_alert.status, "ACTIVE")

    # 13. Deep immutability
    def test_deep_immutability(self) -> None:
        self.sqlite_storage.save_domain_alert(self.alert_alpha, "2026-09-24T12:00:00Z")
        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        # 1. Attribute reassignment blocked (frozen dataclass)
        with self.assertRaises(AttributeError):
            cop.system_status = "TAMPERED"

        # 2. Sequence mutation blocked (tuples instead of lists)
        alert_view = cop.active_alerts[0]
        self.assertIsInstance(alert_view.supporting_event_ids, tuple)
        with self.assertRaises(AttributeError):
            alert_view.supporting_event_ids.append("EVT-FAKE")

        # 3. Mapping mutation blocked (MappingProxyType instead of dict)
        self.assertIsInstance(cop.zones, MappingProxyType)
        with self.assertRaises(TypeError):
            cop.zones["ZONE_ALPHA"] = None

        with self.assertRaises(TypeError):
            cop.counts["total_alerts"] = 999

    # 14. Read-only database invariance
    def test_readonly_database_invariance(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )

        initial_alerts_count = len(self.sqlite_storage.get_all_domain_alerts())
        initial_recs_count = len(self.sqlite_storage.get_all_recommendations())
        initial_audit_count = len(self.sqlite_storage.get_audit_entries())

        # Execute multiple COP queries
        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        for _ in range(5):
            cop_service.get_operational_picture()
            cop_service.get_zone_summaries()
            cop_service.get_active_alerts()
            cop_service.get_recommendation_views()

        # Assert no table rows or audit entries were added or modified
        self.assertEqual(len(self.sqlite_storage.get_all_domain_alerts()), initial_alerts_count)
        self.assertEqual(len(self.sqlite_storage.get_all_recommendations()), initial_recs_count)
        self.assertEqual(len(self.sqlite_storage.get_audit_entries()), initial_audit_count)

    # 15. In-memory storage compatibility
    def test_in_memory_storage_compatibility(self) -> None:
        service = ApprovalService(storage=self.in_memory_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-INMEM",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-INMEM",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-INMEM",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.in_memory_storage, service=service)
        cop = cop_service.get_operational_picture()

        self.assertEqual(cop.counts["total_alerts"], 1)
        self.assertEqual(cop.counts["pending_recommendations"], 1)
        self.assertIn("ZONE_ALPHA", cop.zones)
        self.assertEqual(cop.system_status, "OPERATIONAL")

    # 16. SQLite storage compatibility
    def test_sqlite_storage_compatibility(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-SQLITE",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-SQLITE",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-SQLITE",
                causation_id="ROOT",
                payload=self.alert_beta.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage, service=service)
        cop = cop_service.get_operational_picture()

        self.assertEqual(cop.counts["total_alerts"], 1)
        self.assertIn("ZONE_BETA", cop.zones)
        self.assertEqual(cop.zones["ZONE_BETA"].max_risk_level, "CRITICAL")
        self.assertEqual(cop.system_status, "OPERATIONAL")

    # 17. Audit quarantine reporting
    def test_audit_quarantine_reporting(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec = rec_env.payload
        service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-1",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-5",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="C-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-Q-01",
                    "recommendation_id": rec["recommendation_id"],
                    "evidence_hash": rec["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Authentic.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )
        self.sqlite_storage.close()

        # Simulate database tampering (drop trigger, alter audit entry, recreate trigger)
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("DROP TRIGGER prevent_audit_update;")
        cur = conn.execute("SELECT payload_json FROM audit_entries WHERE sequence_number = 1;")
        p_json = json.loads(cur.fetchone()[0])
        p_json["reason"] = "Tampered unauthorized reason."
        conn.execute(
            "UPDATE audit_entries SET payload_json = ? WHERE sequence_number = 1;",
            (json.dumps(p_json),),
        )
        conn.commit()
        conn.close()

        # Connect with safe_quarantine=True
        storage_quarantined = SQLiteApprovalStorage(self.db_path)
        service_quarantined = ApprovalService(storage=storage_quarantined, safe_quarantine=True)
        self.assertTrue(service_quarantined.is_quarantined)

        # COP must report QUARANTINED without crashing
        cop_service = CentralOperationalPictureService(storage_quarantined, service=service_quarantined)
        cop = cop_service.get_operational_picture()

        self.assertEqual(cop.system_status, "QUARANTINED")
        self.assertFalse(cop.audit_ledger_valid)
        self.assertTrue(len(cop.quarantine_errors) > 0)
        storage_quarantined.close()

    # 18. Egress serialization and EventEnvelope export
    def test_egress_serialization_and_envelope_export(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-01",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-01",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-01",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        # Test .to_dict() serialization
        serialized = cop.to_dict()
        self.assertIsInstance(serialized, dict)
        self.assertEqual(serialized["system_status"], "OPERATIONAL")
        json_str = json.dumps(serialized)
        self.assertIn("ZONE_ALPHA", json_str)

        # Test EventEnvelope export
        env = cop.export_cop_envelope()
        self.assertEqual(env.message_type, "CentralOperationalPicture")
        self.assertIsInstance(env.payload, dict)
        self.assertEqual(env.payload["counts"]["total_alerts"], 1)

    # 19. Remediation M-1: Recommendation created_at never displays valid_until
    def test_remediation_m1_recommendation_created_at_does_not_use_valid_until(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-M1",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-M1",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-M1",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]
        valid_until_str = rec_env.payload["valid_until"]

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        rec_view = next(r for r in cop.pending_recommendations if r.recommendation_id == rec_id)

        # created_at MUST NOT be valid_until
        self.assertNotEqual(rec_view.created_at, valid_until_str)
        # Authoritative Recommendation contract does not have created_at, so must be None
        self.assertIsNone(rec_view.created_at)
        # Serialization preserves None
        self.assertIsNone(rec_view.to_dict()["created_at"])

    # 20. Remediation M-2: Empty constituent alerts lineage returns False
    def test_remediation_m2_empty_constituent_alerts_lineage_is_false(self) -> None:
        # Create an orphan recommendation in storage with no constituent alerts
        orphan_rec = Recommendation(
            recommendation_id="REC-ORPHAN-01",
            alert_ids=[],
            proposed_task="verify equipment",
            rationale="Orphan recommendation for lineage test.",
            evidence_hash="sha256:" + "0" * 64,
            policy_version="1.0.0",
            status=RecommendationStatus.PENDING_REVIEW.value,
            valid_until="2026-12-31T23:59:59Z",
        )
        self.sqlite_storage.save_alerts_and_recommendation([], orphan_rec, "2026-09-24T12:00:00Z")

        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        lineage = cop_service.get_evidence_lineage("REC-ORPHAN-01")

        self.assertIsNotNone(lineage)
        self.assertEqual(len(lineage.constituent_alerts), 0)
        # Empty constituent alerts MUST NOT return lineage_intact=True
        self.assertFalse(lineage.lineage_intact)

    # 21. Remediation L-1: No redundant per-recommendation storage queries during COP generation
    def test_remediation_l1_no_redundant_per_recommendation_queries(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        # Process two separate alerts
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-L1-A",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-L1",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-L1-A",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-L1-B",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-L1",
                producer="module-3",
                produced_at="2026-09-24T12:05:00Z",
                correlation_id="C-L1-B",
                causation_id="ROOT",
                payload=self.alert_beta.to_dict(),
            )
        )

        cop_service = CentralOperationalPictureService(self.sqlite_storage)

        # Spy on get_alerts_for_recommendation to ensure it is NOT called inside get_operational_picture loop
        per_rec_query_count = [0]
        original_get_alerts_for_rec = self.sqlite_storage.get_alerts_for_recommendation

        def tracked_get_alerts_for_recommendation(rec_id: str):
            per_rec_query_count[0] += 1
            return original_get_alerts_for_rec(rec_id)

        self.sqlite_storage.get_alerts_for_recommendation = tracked_get_alerts_for_recommendation
        try:
            cop = cop_service.get_operational_picture()
            self.assertEqual(cop.counts["total_recommendations"], 2)
            # get_alerts_for_recommendation should NOT be called in N+1 loop because all_alerts_by_rec was pre-loaded
            self.assertEqual(per_rec_query_count[0], 0)
        finally:
            self.sqlite_storage.get_alerts_for_recommendation = original_get_alerts_for_rec

    # 22. Remediation L-2: Original approval audit reference preserved after invalidation
    def test_remediation_l2_approval_audit_ref_preserved_after_invalidation(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-L2",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-L2",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-L2",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]

        # Human operator approval
        app_status_env = service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-L2",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-L2",
                producer="module-5",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="C-L2",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-L2-PRESERVE",
                    "recommendation_id": rec_id,
                    "evidence_hash": rec_env.payload["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Calibration verified for preservation test.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )
        original_approval_audit_ref = app_status_env.payload["audit_ref"]

        # Invalidate via modified telemetry
        altered = DomainAlert(
            alert_id=self.alert_alpha.alert_id,
            supporting_event_ids=["EVT-ALTERED-99"],
            risk_level="CRITICAL",
            confidence=0.99,
            explanation="Thermal spike altering evidence.",
            missing_evidence=[],
            valid_until=self.alert_alpha.valid_until,
            zone="ZONE_ALPHA",
        )
        service.check_and_apply_invalidation(rec_id, current_alerts=[altered])

        # Find the invalidation audit entry hash
        audit_entries = self.sqlite_storage.get_audit_entries()
        inv_audit_entry = next(e for e in audit_entries if e.decision == "INVALIDATED")
        invalidation_entry_hash = inv_audit_entry.entry_hash

        # Verification: invalidation entry must have a different hash than approval entry
        self.assertNotEqual(original_approval_audit_ref, invalidation_entry_hash)

        # Query COP
        cop_service = CentralOperationalPictureService(self.sqlite_storage)
        cop = cop_service.get_operational_picture()

        rec_view = next(r for r in cop.invalidated_recommendations if r.recommendation_id == rec_id)
        self.assertIsNotNone(rec_view.approval_decision)

        # ApprovalDecisionView.audit_ref MUST point to the original approval audit entry, NOT the invalidation entry
        self.assertEqual(rec_view.approval_decision.audit_ref, original_approval_audit_ref)
        self.assertNotEqual(rec_view.approval_decision.audit_ref, invalidation_entry_hash)

        # Invalidation entry remains accessible in recent activity
        recent_entry_hashes = [a["entry_hash"] for a in cop.recent_activity]
        self.assertIn(invalidation_entry_hash, recent_entry_hashes)
        self.assertIn(original_approval_audit_ref, recent_entry_hashes)

    # 23. Remediation L-3: Negative tampering test for evidence lineage mismatch
    def test_remediation_l3_negative_tampering_lineage_mismatch(self) -> None:
        service = ApprovalService(storage=self.sqlite_storage)
        rec_env = service.process_domain_alert(
            EventEnvelope(
                message_id="MSG-L3",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-L3",
                producer="module-3",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="C-L3",
                causation_id="ROOT",
                payload=self.alert_alpha.to_dict(),
            )
        )
        rec_id = rec_env.payload["recommendation_id"]

        cop_service = CentralOperationalPictureService(self.sqlite_storage)

        # Before tampering: lineage is intact
        lineage_before = cop_service.get_evidence_lineage(rec_id)
        self.assertIsNotNone(lineage_before)
        self.assertTrue(lineage_before.lineage_intact)

        # Now tamper with constituent alert in storage directly
        # (alter confidence inside payload_json without updating recommendation evidence_hash)
        conn = self.sqlite_storage._get_connection()
        with self.sqlite_storage._lock:
            cur = conn.execute("SELECT payload_json FROM domain_alerts WHERE alert_id = ?;", (self.alert_alpha.alert_id,))
            p_json = json.loads(cur.fetchone()[0])
            p_json["confidence"] = 0.123456  # tampered value
            conn.execute(
                "UPDATE domain_alerts SET payload_json = ? WHERE alert_id = ?;",
                (json.dumps(p_json), self.alert_alpha.alert_id),
            )

        # Query lineage after tampering: must genuinely detect mismatch and evaluate to False
        lineage_after = cop_service.get_evidence_lineage(rec_id)
        self.assertIsNotNone(lineage_after)
        self.assertFalse(lineage_after.lineage_intact)


if __name__ == "__main__":
    unittest.main()

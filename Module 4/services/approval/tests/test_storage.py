"""Tests for SQLite Persistent Storage and Recovery in Module 4.

Verifies:
1. Database creation, pragmas (foreign keys, WAL mode, synchronous=FULL).
2. Table and index creation across all 7 approved tables.
3. Alert persistence with full payload and metadata.
4. Recommendation persistence with evidence hash and upstream bindings.
5. Approval decision persistence and atomic state transition.
6. Rejection decision persistence and audit recording.
7. Audit persistence and cryptographic chain verification.
8. Append-only enforcement via SQLite engine-level triggers.
9. Transaction atomicity and rollback on error.
10. Duplicate / replay decision prevention across service restarts.
11. Full state recovery after service restart.
12. Audit ledger verification after restart and detection of tampering.
13. Invalidation history persistence and recovery.
14. Concurrent approval attempt handling and conflict prevention.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from services.approval.audit import (
    AuditEntry,
    AuditIntegrityError,
    AuditLedger,
    verify_audit_ledger,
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
from services.approval.evidence import compute_evidence_hash
from services.approval.invalidation import InvalidationRecord
from services.approval.service import ApprovalService
from services.approval.storage import (
    InMemoryApprovalStorage,
    SQLiteApprovalStorage,
)


class TestSQLiteStorage(unittest.TestCase):
    """Test suite for SQLiteApprovalStorage and restart recovery."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_module4_approval.db"
        self.storage = SQLiteApprovalStorage(self.db_path)

        # Baseline alert envelope
        self.alert_payload = {
            "alert_id": "ALT-STOR-001",
            "supporting_event_ids": ["EVT-10", "EVT-20"],
            "risk_level": "HIGH",
            "confidence": 0.92,
            "explanation": "Critical pressure anomaly detected in primary coolant loop.",
            "missing_evidence": [],
            "valid_until": "2026-12-31T23:59:59Z",
            "fusion_run_id": "FUS-RUN-888",
            "primary_class": "PRESSURE_ANOMALY",
            "zone": "ZONE_ALPHA",
            "risk_score": 0.95,
        }
        self.alert_envelope = EventEnvelope(
            message_id="MSG-ALT-001",
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id="RUN-STOR-001",
            producer="module-3-domain-sensor",
            produced_at="2026-09-24T12:00:00Z",
            correlation_id="CORR-STOR-01",
            causation_id="ROOT-STOR-01",
            payload=self.alert_payload,
        )

    def tearDown(self) -> None:
        self.storage.close()
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    # 1. Database creation & PRAGMA verification
    def test_database_creation_and_pragmas(self) -> None:
        conn = self.storage._get_connection()

        # Verify foreign keys ON on storage connection
        fk_cursor = conn.execute("PRAGMA foreign_keys;")
        self.assertEqual(fk_cursor.fetchone()[0], 1)

        # Verify WAL mode
        jm_cursor = conn.execute("PRAGMA journal_mode;")
        self.assertEqual(jm_cursor.fetchone()[0].lower(), "wal")

        # Verify synchronous FULL (2)
        sync_cursor = conn.execute("PRAGMA synchronous;")
        self.assertEqual(sync_cursor.fetchone()[0], 2)

        # Verify foreign key constraint enforcement
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO recommendation_alerts (recommendation_id, alert_id) VALUES ('NON-EXISTENT', 'ALT-999');"
            )

    # 2. Table and index creation
    def test_table_and_index_creation(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        cur = conn.cursor()

        # Query all user tables
        cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = {row[0] for row in cur.fetchall()}

        expected_tables = {
            "domain_alerts",
            "recommendations",
            "recommendation_alerts",
            "approval_decisions",
            "audit_entries",
            "invalidation_history",
            "processed_decisions",
        }
        for table in expected_tables:
            self.assertIn(table, tables, f"Expected table '{table}' not found in database.")

        # Query indexes
        cur.execute("SELECT name FROM sqlite_master WHERE type='index';")
        indexes = {row[0] for row in cur.fetchall()}
        expected_indexes = {
            "idx_domain_alerts_status",
            "idx_domain_alerts_valid_until",
            "idx_recommendations_status",
            "idx_recommendations_evidence_hash",
            "idx_approval_decisions_rec_id",
            "idx_audit_entries_rec_id",
            "idx_audit_entries_entry_hash",
            "idx_invalidation_rec_id",
        }
        for idx in expected_indexes:
            self.assertIn(idx, indexes, f"Expected index '{idx}' not found.")

        # Query triggers
        cur.execute("SELECT name FROM sqlite_master WHERE type='trigger';")
        triggers = {row[0] for row in cur.fetchall()}
        self.assertIn("prevent_audit_update", triggers)
        self.assertIn("prevent_audit_delete", triggers)

        conn.close()

    # 3. Alert persistence
    def test_alert_persistence(self) -> None:
        alert = DomainAlert.from_dict(self.alert_payload)
        ev_hash = compute_evidence_hash([alert])
        rec = Recommendation(
            recommendation_id="REC-TEST-001",
            alert_ids=[alert.alert_id],
            proposed_task="inspect area",
            rationale="Test rationale",
            status=RecommendationStatus.PENDING_REVIEW.value,
            valid_until=alert.valid_until,
            evidence_hash=ev_hash,
            policy_version="1.0.0",
            upstream_evidence_hashes=[ev_hash],
        )

        self.storage.save_alerts_and_recommendation([alert], rec, "2026-09-24T12:00:00Z")

        # Retrieve constituent alerts
        recovered_alerts = self.storage.get_alerts_for_recommendation("REC-TEST-001")
        self.assertEqual(len(recovered_alerts), 1)
        r_alert = recovered_alerts[0]
        self.assertEqual(r_alert.alert_id, "ALT-STOR-001")
        self.assertEqual(r_alert.risk_level, "HIGH")
        self.assertEqual(r_alert.fusion_run_id, "FUS-RUN-888")
        self.assertEqual(r_alert.zone, "ZONE_ALPHA")
        self.assertEqual(r_alert.risk_score, 0.95)

        # Retrieve all alerts mapping
        all_alerts = self.storage.get_all_alerts()
        self.assertIn("REC-TEST-001", all_alerts)
        self.assertEqual(len(all_alerts["REC-TEST-001"]), 1)

    # 4. Recommendation persistence
    def test_recommendation_persistence(self) -> None:
        alert = DomainAlert.from_dict(self.alert_payload)
        ev_hash = compute_evidence_hash([alert])
        rec = Recommendation(
            recommendation_id="REC-TEST-002",
            alert_ids=[alert.alert_id],
            proposed_task="verify equipment",
            rationale="Isolation required due to pressure variance.",
            status=RecommendationStatus.PENDING_REVIEW.value,
            valid_until=alert.valid_until,
            evidence_hash=ev_hash,
            policy_version="1.0.0",
            upstream_evidence_hashes=[ev_hash],
        )
        self.storage.save_alerts_and_recommendation([alert], rec, "2026-09-24T12:00:00Z")

        fetched_rec = self.storage.get_recommendation("REC-TEST-002")
        self.assertIsNotNone(fetched_rec)
        self.assertEqual(fetched_rec.recommendation_id, "REC-TEST-002")
        self.assertEqual(fetched_rec.proposed_task, "verify equipment")
        self.assertEqual(fetched_rec.status, RecommendationStatus.PENDING_REVIEW.value)
        self.assertEqual(fetched_rec.evidence_hash, ev_hash)
        self.assertEqual(fetched_rec.upstream_evidence_hashes, [ev_hash])

    # 5. Approval persistence
    def test_approval_persistence(self) -> None:
        service = ApprovalService(storage=self.storage)
        rec_env = service.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload

        dec_payload = {
            "decision_id": "DEC-STOR-001",
            "recommendation_id": rec["recommendation_id"],
            "evidence_hash": rec["evidence_hash"],
            "operator_id": "OPR-SARAH",
            "role": "VALID_OPERATOR",
            "decision": DecisionType.APPROVED.value,
            "reason": "Physical validation complete.",
            "signed_at": "2026-09-24T13:00:00Z",
        }
        dec_env = EventEnvelope(
            message_id="MSG-DEC-001",
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id="RUN-STOR-001",
            producer="module-5-operator-console",
            produced_at="2026-09-24T13:00:00Z",
            correlation_id="CORR-STOR-01",
            causation_id=rec_env.message_id,
            payload=dec_payload,
        )

        status_env = service.process_approval_decision(dec_env)
        self.assertEqual(status_env.payload["status"], RecommendationStatus.APPROVED.value)

        # Check DB directly
        db_rec = self.storage.get_recommendation(rec["recommendation_id"])
        self.assertIsNotNone(db_rec)
        self.assertEqual(db_rec.status, RecommendationStatus.APPROVED.value)

        db_app = self.storage.get_approval(rec["recommendation_id"])
        self.assertIsNotNone(db_app)
        self.assertEqual(db_app.decision_id, "DEC-STOR-001")
        self.assertEqual(db_app.operator_id, "OPR-SARAH")

    # 6. Rejection persistence
    def test_rejection_persistence(self) -> None:
        service = ApprovalService(storage=self.storage)
        rec_env = service.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload

        dec_payload = {
            "decision_id": "DEC-STOR-002",
            "recommendation_id": rec["recommendation_id"],
            "evidence_hash": rec["evidence_hash"],
            "operator_id": "OPR-SARAH",
            "role": "VALID_OPERATOR",
            "decision": DecisionType.REJECTED.value,
            "reason": "Sensor reading verified as false positive.",
            "signed_at": "2026-09-24T13:00:00Z",
        }
        dec_env = EventEnvelope(
            message_id="MSG-DEC-002",
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id="RUN-STOR-001",
            producer="module-5-operator-console",
            produced_at="2026-09-24T13:00:00Z",
            correlation_id="CORR-STOR-01",
            causation_id=rec_env.message_id,
            payload=dec_payload,
        )

        status_env = service.process_approval_decision(dec_env)
        self.assertEqual(status_env.payload["status"], RecommendationStatus.REJECTED.value)

        db_rec = self.storage.get_recommendation(rec["recommendation_id"])
        self.assertIsNotNone(db_rec)
        self.assertEqual(db_rec.status, RecommendationStatus.REJECTED.value)

        # Check audit entry in storage
        entries = self.storage.get_audit_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].decision, "REJECTED")
        self.assertEqual(entries[0].state_transition, "Pending Review -> Rejected")

    # 7. Audit persistence & SHA-256 chain verification
    def test_audit_persistence(self) -> None:
        service = ApprovalService(storage=self.storage)
        rec_env = service.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload

        # 1. Valid approval
        service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-01",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-AUD-001",
                    "recommendation_id": rec["recommendation_id"],
                    "evidence_hash": rec["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "First approval.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        entries = self.storage.get_audit_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].sequence_number, 1)

        # Ledger verification directly on storage entries
        ver_result = verify_audit_ledger(entries)
        self.assertTrue(ver_result.is_valid)
        self.assertEqual(ver_result.entries_checked, 1)

    # 8. Append-only enforcement via SQLite engine-level triggers
    def test_append_only_enforcement(self) -> None:
        service = ApprovalService(storage=self.storage)
        rec_env = service.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload

        service.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-01",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-AUD-002",
                    "recommendation_id": rec["recommendation_id"],
                    "evidence_hash": rec["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Genuine approval.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        conn = sqlite3.connect(str(self.db_path))
        # Attempt raw SQL UPDATE on audit_entries
        with self.assertRaises(sqlite3.DatabaseError) as update_err:
            conn.execute("UPDATE audit_entries SET reason = 'tampered' WHERE sequence_number = 1;")
        self.assertIn("strictly append-only", str(update_err.exception))

        # Attempt raw SQL DELETE on audit_entries
        with self.assertRaises(sqlite3.DatabaseError) as delete_err:
            conn.execute("DELETE FROM audit_entries WHERE sequence_number = 1;")
        self.assertIn("strictly append-only", str(delete_err.exception))

        conn.close()

    # 9. Transaction atomicity and rollback
    def test_transaction_rollback(self) -> None:
        # Verify that explicit transaction rollback leaves state pristine
        initial_count = len(self.storage.get_all_recommendations())

        try:
            with self.storage.transaction() as cur:
                cur.execute(
                    """
                    INSERT INTO recommendations (
                        recommendation_id, proposed_task, status, evidence_hash,
                        policy_version, valid_until, created_at, rationale,
                        upstream_hashes_json, payload_json
                    ) VALUES ('REC-FAIL', 'none', 'Draft', 'hash', '1.0', 'time', 'time', 'rat', '[]', '{}');
                    """
                )
                # Force failure
                raise RuntimeError("Simulated transaction fault.")
        except RuntimeError:
            pass

        # Ensure recommendation was rolled back
        self.assertEqual(len(self.storage.get_all_recommendations()), initial_count)
        self.assertIsNone(self.storage.get_recommendation("REC-FAIL"))

    # 10. Duplicate / replay decision prevention across restart
    def test_duplicate_decision_prevention(self) -> None:
        service1 = ApprovalService(storage=self.storage)
        rec_env = service1.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload

        dec_env = EventEnvelope(
            message_id="MSG-DEC-REPLAY",
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id="RUN-STOR-001",
            producer="module-5-operator-console",
            produced_at="2026-09-24T13:00:00Z",
            correlation_id="CORR-01",
            causation_id=rec_env.message_id,
            payload={
                "decision_id": "DEC-REPLAY-999",
                "recommendation_id": rec["recommendation_id"],
                "evidence_hash": rec["evidence_hash"],
                "operator_id": "OPR-SARAH",
                "role": "VALID_OPERATOR",
                "decision": DecisionType.APPROVED.value,
                "reason": "First legitimate execution.",
                "signed_at": "2026-09-24T13:00:00Z",
            },
        )

        res1 = service1.process_approval_decision(dec_env)
        self.assertEqual(res1.payload["status"], RecommendationStatus.APPROVED.value)

        # Immediate replay attempt on same service
        res2 = service1.process_approval_decision(dec_env)
        self.assertEqual(res2.payload["status"], "Rejected")
        self.assertIn("Replay detected", res2.payload["reason"])

        # Close service and simulate complete application restart
        self.storage.close()
        storage2 = SQLiteApprovalStorage(self.db_path)
        service2 = ApprovalService(storage=storage2)

        # Replay attempt after restart must still be rejected!
        res3 = service2.process_approval_decision(dec_env)
        self.assertEqual(res3.payload["status"], "Rejected")
        self.assertIn("Replay detected", res3.payload["reason"])
        storage2.close()

    # 11. State recovery across service restart
    def test_restart_recovery(self) -> None:
        service1 = ApprovalService(storage=self.storage)
        rec_env1 = service1.process_domain_alert(self.alert_envelope)
        rec1 = rec_env1.payload

        # Approve recommendation 1
        service1.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-REC1",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-01",
                causation_id=rec_env1.message_id,
                payload={
                    "decision_id": "DEC-RECOVERY-001",
                    "recommendation_id": rec1["recommendation_id"],
                    "evidence_hash": rec1["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Approved before restart.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        # Invalidate recommendation 1
        altered_alert = DomainAlert.from_dict(self.alert_payload)
        altered_alert = DomainAlert(
            alert_id=altered_alert.alert_id,
            supporting_event_ids=["EVT-NEW-99"],
            risk_level="CRITICAL",
            confidence=0.99,
            explanation="Telemetry escalated.",
            missing_evidence=[],
            valid_until=altered_alert.valid_until,
        )
        inv_result = service1.check_and_apply_invalidation(
            rec1["recommendation_id"],
            current_alerts=[altered_alert],
        )
        self.assertTrue(inv_result.is_invalidated)

        # Ingest recommendation 2 and reject it
        alert_payload_2 = dict(self.alert_payload, alert_id="ALT-STOR-002")
        rec_env2 = service1.process_domain_alert(
            EventEnvelope(
                message_id="MSG-ALT-002",
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-3-domain-sensor",
                produced_at="2026-09-24T12:00:00Z",
                correlation_id="CORR-02",
                causation_id="ROOT-02",
                payload=alert_payload_2,
            )
        )
        rec2 = rec_env2.payload
        service1.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-REC2",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-02",
                causation_id=rec_env2.message_id,
                payload={
                    "decision_id": "DEC-RECOVERY-002",
                    "recommendation_id": rec2["recommendation_id"],
                    "evidence_hash": rec2["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.REJECTED.value,
                    "reason": "Rejected before restart.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        # Audit ledger count on service 1
        self.assertEqual(len(service1.audit_ledger), 3)

        # Simulate complete restart
        self.storage.close()
        storage2 = SQLiteApprovalStorage(self.db_path)
        service2 = ApprovalService(storage=storage2)

        # Verify recommendation 1 recovered with Invalidated status
        recovered_rec1 = service2.get_recommendation(rec1["recommendation_id"])
        self.assertIsNotNone(recovered_rec1)
        self.assertEqual(recovered_rec1.status, RecommendationStatus.INVALIDATED.value)

        # Verify recommendation 2 recovered with Rejected status
        recovered_rec2 = service2.get_recommendation(rec2["recommendation_id"])
        self.assertIsNotNone(recovered_rec2)
        self.assertEqual(recovered_rec2.status, RecommendationStatus.REJECTED.value)

        # Verify constituent alerts recovered
        self.assertIn(rec1["recommendation_id"], service2._alerts)
        self.assertIn(rec2["recommendation_id"], service2._alerts)

        # Verify invalidation history recovered
        inv_history = service2.invalidation_detector.get_invalidation_history(rec1["recommendation_id"])
        self.assertEqual(len(inv_history), 1)
        self.assertEqual(inv_history[0].previous_approval.decision_id, "DEC-RECOVERY-001")

        # Verify audit ledger recovered and cryptographically valid
        self.assertEqual(len(service2.audit_ledger), 3)
        audit_res = service2.verify_audit()
        self.assertTrue(audit_res.is_valid)
        self.assertEqual(audit_res.entries_checked, 3)

        storage2.close()

    # 12. Audit ledger verification after restart and tamper detection
    def test_audit_verification_after_restart(self) -> None:
        service1 = ApprovalService(storage=self.storage)
        rec_env = service1.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload

        service1.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-TAMPER",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-TAMPER-001",
                    "recommendation_id": rec["recommendation_id"],
                    "evidence_hash": rec["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Authentic approval.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )
        self.storage.close()

        # Simulate tampering on the persisted database by bypassing triggers (drop triggers, tamper, recreate)
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("DROP TRIGGER prevent_audit_update;")
        # Tamper payload_json inside audit_entries
        cur = conn.execute("SELECT payload_json FROM audit_entries WHERE sequence_number = 1;")
        entry_payload = json.loads(cur.fetchone()[0])
        entry_payload["reason"] = "Tampered reason by unauthorized actor."
        conn.execute(
            "UPDATE audit_entries SET payload_json = ? WHERE sequence_number = 1;",
            (json.dumps(entry_payload),),
        )
        conn.commit()
        conn.close()

        # 1. Startup with default safe_quarantine=False should raise AuditIntegrityError
        storage2 = SQLiteApprovalStorage(self.db_path)
        with self.assertRaises(AuditIntegrityError) as err_ctx:
            ApprovalService(storage=storage2, safe_quarantine=False)
        self.assertIn("Audit ledger integrity failure on startup", str(err_ctx.exception))
        storage2.close()

        # 2. Startup with safe_quarantine=True enters quarantine and blocks calls
        storage3 = SQLiteApprovalStorage(self.db_path)
        service_quarantined = ApprovalService(storage=storage3, safe_quarantine=True)
        self.assertTrue(service_quarantined.is_quarantined)

        # Quarantined service rejects operational calls
        with self.assertRaises(AuditIntegrityError):
            service_quarantined.process_domain_alert(self.alert_envelope)
        storage3.close()

    # 13. Invalidation history recovery
    def test_invalidation_history_recovery(self) -> None:
        service1 = ApprovalService(storage=self.storage)
        rec_env = service1.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload
        rec_id = rec["recommendation_id"]

        # Approve
        service1.process_approval_decision(
            EventEnvelope(
                message_id="MSG-DEC-INV1",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": "DEC-INV-001",
                    "recommendation_id": rec_id,
                    "evidence_hash": rec["evidence_hash"],
                    "operator_id": "OPR-SARAH",
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": "Initial approval for field.",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
        )

        # Invalidate due to policy change
        inv_res = service1.check_and_apply_invalidation(
            rec_id,
            new_policy_version="2.0.0",
        )
        self.assertTrue(inv_res.is_invalidated)

        # Reinitiate review cycle
        service1.reinitiate_review_cycle(rec_id)
        self.assertEqual(service1.get_recommendation(rec_id).status, RecommendationStatus.PENDING_REVIEW.value)

        # Restart service
        self.storage.close()
        storage2 = SQLiteApprovalStorage(self.db_path)
        service2 = ApprovalService(storage=storage2)

        # Status should remain Pending Review
        self.assertEqual(service2.get_recommendation(rec_id).status, RecommendationStatus.PENDING_REVIEW.value)

        # Invalidation history must be present
        history = service2.invalidation_detector.get_invalidation_history(rec_id)
        self.assertEqual(len(history), 1)
        self.assertIn("Policy version changed", history[0].invalidation_reason)
        self.assertEqual(history[0].previous_approval.decision_id, "DEC-INV-001")
        storage2.close()

    # 14. Concurrent approval attempts
    def test_concurrent_approval_attempts(self) -> None:
        service = ApprovalService(storage=self.storage)
        rec_env = service.process_domain_alert(self.alert_envelope)
        rec = rec_env.payload
        rec_id = rec["recommendation_id"]

        def submit_decision(op_id: str, dec_id: str) -> str:
            env = EventEnvelope(
                message_id=f"MSG-{dec_id}",
                message_type="ApprovalDecision",
                schema_version="1.0.0",
                run_id="RUN-STOR-001",
                producer="module-5-operator-console",
                produced_at="2026-09-24T13:00:00Z",
                correlation_id="CORR-01",
                causation_id=rec_env.message_id,
                payload={
                    "decision_id": dec_id,
                    "recommendation_id": rec_id,
                    "evidence_hash": rec["evidence_hash"],
                    "operator_id": op_id,
                    "role": "VALID_OPERATOR",
                    "decision": DecisionType.APPROVED.value,
                    "reason": f"Approval by {op_id}",
                    "signed_at": "2026-09-24T13:00:00Z",
                },
            )
            res = service.process_approval_decision(env)
            return res.payload["status"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            future1 = executor.submit(submit_decision, "OPR-ALPHA", "DEC-CONC-1")
            future2 = executor.submit(submit_decision, "OPR-BETA", "DEC-CONC-2")
            statuses = [future1.result(), future2.result()]

        # Exactly one must be Approved, and the other must be Rejected (cannot approve twice!)
        self.assertEqual(statuses.count(RecommendationStatus.APPROVED.value), 1)
        self.assertEqual(statuses.count("Rejected"), 1)

        # Final recommendation state must be Approved
        final_rec = service.get_recommendation(rec_id)
        self.assertEqual(final_rec.status, RecommendationStatus.APPROVED.value)

        # Both attempts are safely logged in the audit ledger
        self.assertEqual(len(service.audit_ledger), 2)
        audit_res = service.verify_audit()
        self.assertTrue(audit_res.is_valid)


if __name__ == "__main__":
    unittest.main()

"""Regression tests for Module 4 Persistence Defects.

Verifies:
TASK A — AUDIT-M4-01: Duplicate alert ingestion
1. Same alert ingested twice using SQLite does not raise IntegrityError.
2. Same alert ingested twice using in-memory storage.
3. Re-ingesting an already approved recommendation preserves Approved state and approval decision.
4. Re-ingesting a rejected recommendation preserves Rejected state.
5. Re-ingesting a completed recommendation preserves Completed state.
6. Re-ingesting an invalidated recommendation preserves Invalidated state.
7. Re-ingestion after process restart preserves state and causes no duplicate primary key error.
8. Multiple identical alerts in one batch are safely deduplicated.
9. Changed evidence follows the correct invalidation/review path.
10. No duplicate audit records or approval records are created unnecessarily.

TASK B — AUDIT-M4-03: Invalidation persistence rollback
11. Successful invalidation still persists.
12. Simulated storage failure during invalidation raises error and does not falsely report success.
13. Previous recommendation state is restored after persistence failure.
14. Newly appended audit entry is removed after persistence failure.
15. Earlier audit entries remain intact and cryptographic chain remains valid.
16. A subsequent valid invalidation can still succeed after transient failure.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Optional, Sequence

from services.approval.audit import AuditEntry, verify_audit_ledger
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
from services.approval.state_machine import apply_transition
from services.approval.storage import (
    InMemoryApprovalStorage,
    SQLiteApprovalStorage,
)


class FaultInjectionSQLiteStorage(SQLiteApprovalStorage):
    """Subclass of SQLiteApprovalStorage with controllable persistence failure injection."""

    def __init__(self, db_path: str | Path) -> None:
        super().__init__(db_path)
        self.fail_record_invalidation = False

    def record_invalidation(
        self,
        invalidation_record: InvalidationRecord,
        updated_recommendation: Recommendation,
        audit_entry: AuditEntry,
    ) -> None:
        if self.fail_record_invalidation:
            raise sqlite3.OperationalError("Simulated disk I/O error during invalidation persistence.")
        super().record_invalidation(invalidation_record, updated_recommendation, audit_entry)


class TestPersistenceDefectsRegression(unittest.TestCase):
    """Test suite covering AUDIT-M4-01 and AUDIT-M4-03 regression requirements."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "regression_defects.db"
        self.sqlite_storage = SQLiteApprovalStorage(self.db_path)
        self.in_memory_storage = InMemoryApprovalStorage()

        self.alert_data = {
            "alert_id": "ALT-DEFECT-001",
            "supporting_event_ids": ["EVT-DEFECT-101"],
            "risk_level": "HIGH",
            "confidence": 0.88,
            "explanation": "Overheating observed in primary turbine chamber.",
            "missing_evidence": [],
            "valid_until": "2026-12-01T12:00:00Z",
            "fusion_run_id": "RUN-DEFECT-001",
            "zone": "ZONE_TURBINE_A",
            "risk_score": 0.88,
        }
        self.domain_alert = DomainAlert.from_dict(self.alert_data)

    def tearDown(self) -> None:
        self.sqlite_storage.close()
        self.temp_dir.cleanup()

    def _create_alert_envelope(self, alert: Optional[DomainAlert] = None) -> EventEnvelope:
        target_alert = alert or self.domain_alert
        return EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id="RUN-DEFECT-001",
            producer="services/domain-fusion",
            produced_at="2026-11-01T10:00:00Z",
            correlation_id="CORR-DEFECT-001",
            causation_id="ROOT",
            payload=target_alert.to_dict(),
        )

    def _approve_recommendation(
        self,
        service: ApprovalService,
        rec_id: str,
        evidence_hash: str,
    ) -> EventEnvelope:
        decision = ApprovalDecision(
            decision_id=f"DEC-APP-{uuid.uuid4().hex[:8]}",
            recommendation_id=rec_id,
            evidence_hash=evidence_hash,
            operator_id="OPR-CHIEF-01",
            role="CHIEF_ENGINEER",
            decision=DecisionType.APPROVED.value,
            reason="Confirmed high temperature readings via auxiliary telemetry.",
            signed_at="2026-11-01T10:05:00Z",
        )
        env = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id="RUN-DEFECT-001",
            producer="ui/operator-console",
            produced_at="2026-11-01T10:05:00Z",
            correlation_id="CORR-DEFECT-001",
            causation_id="CAUS-001",
            payload=decision.to_dict(),
        )
        return service.process_approval_decision(env)

    # -------------------------------------------------------------------------
    # TASK A — AUDIT-M4-01: Duplicate alert ingestion
    # -------------------------------------------------------------------------

    def test_duplicate_alert_ingestion_sqlite(self) -> None:
        """Same alert ingested twice using SQLite must not crash with IntegrityError."""
        service = ApprovalService(storage=self.sqlite_storage)
        env1 = self._create_alert_envelope()
        out_env1 = service.process_domain_alert(env1)
        rec_id_1 = out_env1.payload["recommendation_id"]

        # Re-ingest identical alert
        env2 = self._create_alert_envelope()
        out_env2 = service.process_domain_alert(env2)
        rec_id_2 = out_env2.payload["recommendation_id"]

        self.assertEqual(rec_id_1, rec_id_2)
        self.assertEqual(out_env2.payload["status"], RecommendationStatus.PENDING_REVIEW.value)

        # Confirm only one row exists in SQLite recommendations
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM recommendations WHERE recommendation_id = ?", (rec_id_1,))
        self.assertEqual(cur.fetchone()[0], 1)
        conn.close()

    def test_duplicate_alert_ingestion_in_memory(self) -> None:
        """Same alert ingested twice using in-memory storage must not duplicate or corrupt."""
        service = ApprovalService(storage=self.in_memory_storage)
        env1 = self._create_alert_envelope()
        out_env1 = service.process_domain_alert(env1)
        rec_id_1 = out_env1.payload["recommendation_id"]

        env2 = self._create_alert_envelope()
        out_env2 = service.process_domain_alert(env2)
        rec_id_2 = out_env2.payload["recommendation_id"]

        self.assertEqual(rec_id_1, rec_id_2)
        self.assertEqual(out_env2.payload["status"], RecommendationStatus.PENDING_REVIEW.value)
        self.assertEqual(len(service.storage.get_all_recommendations()), 1)

    def test_reingest_already_approved_recommendation(self) -> None:
        """Re-ingesting an already approved recommendation must NEVER reset to Pending Review."""
        for storage_type, storage in [("sqlite", self.sqlite_storage), ("in_memory", self.in_memory_storage)]:
            with self.subTest(storage=storage_type):
                service = ApprovalService(storage=storage)
                env = self._create_alert_envelope()
                out_rec = service.process_domain_alert(env)
                rec_id = out_rec.payload["recommendation_id"]
                ev_hash = out_rec.payload["evidence_hash"]

                # Approve the recommendation
                self._approve_recommendation(service, rec_id, ev_hash)
                self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)

                # Re-ingest the exact same alert
                reingest_env = self._create_alert_envelope()
                out_reingest = service.process_domain_alert(reingest_env)

                # Must remain APPROVED in outbound envelope, in-memory, and in storage
                self.assertEqual(out_reingest.payload["status"], RecommendationStatus.APPROVED.value)
                self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)

                stored_rec = storage.get_recommendation(rec_id)
                self.assertIsNotNone(stored_rec)
                self.assertEqual(stored_rec.status, RecommendationStatus.APPROVED.value)

                # Approval record must remain intact
                approval = storage.get_approval(rec_id)
                self.assertIsNotNone(approval)
                self.assertEqual(approval.decision, DecisionType.APPROVED.value)

    def test_reingest_rejected_recommendation(self) -> None:
        """Re-ingesting a rejected recommendation must preserve the Rejected state."""
        service = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        # Reject the recommendation
        rej_decision = ApprovalDecision(
            decision_id=f"DEC-REJ-{uuid.uuid4().hex[:8]}",
            recommendation_id=rec_id,
            evidence_hash=ev_hash,
            operator_id="OPR-SAFETY-01",
            role="SAFETY_OFFICER",
            decision=DecisionType.REJECTED.value,
            reason="Unsafe conditions detected; task rejected.",
            signed_at="2026-11-01T10:06:00Z",
        )
        rej_env = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id="RUN-DEFECT-001",
            producer="ui/operator-console",
            produced_at="2026-11-01T10:06:00Z",
            correlation_id="CORR-DEFECT-001",
            causation_id="CAUS-001",
            payload=rej_decision.to_dict(),
        )
        service.process_approval_decision(rej_env)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.REJECTED.value)

        # Re-ingest
        reingest_env = self._create_alert_envelope()
        out_reingest = service.process_domain_alert(reingest_env)

        self.assertEqual(out_reingest.payload["status"], RecommendationStatus.REJECTED.value)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.REJECTED.value)

    def test_reingest_completed_recommendation(self) -> None:
        """Re-ingesting a completed recommendation must preserve Completed state."""
        service = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)
        approved_rec = service.get_recommendation(rec_id)

        # Transition Approved -> Completed via state machine
        completed_rec = apply_transition(approved_rec, RecommendationStatus.COMPLETED.value)
        service.storage.update_recommendation(completed_rec)
        service._recommendations[rec_id] = completed_rec
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.COMPLETED.value)

        # Re-ingest
        reingest_env = self._create_alert_envelope()
        out_reingest = service.process_domain_alert(reingest_env)

        self.assertEqual(out_reingest.payload["status"], RecommendationStatus.COMPLETED.value)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.COMPLETED.value)

    def test_reingest_invalidated_recommendation(self) -> None:
        """Re-ingesting an invalidated recommendation must preserve Invalidated state."""
        service = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)

        # Explicitly invalidate
        service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.INVALIDATED.value)

        # Re-ingest
        reingest_env = self._create_alert_envelope()
        out_reingest = service.process_domain_alert(reingest_env)

        self.assertEqual(out_reingest.payload["status"], RecommendationStatus.INVALIDATED.value)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.INVALIDATED.value)

    def test_reingestion_after_process_restart(self) -> None:
        """Re-ingestion after process restart must be safe and preserve Approved state."""
        service1 = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service1.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service1, rec_id, ev_hash)
        self.sqlite_storage.close()

        # Simulate service restart with fresh process instance connecting to same database
        reopened_storage = SQLiteApprovalStorage(self.db_path)
        service2 = ApprovalService(storage=reopened_storage)

        self.assertEqual(service2.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)

        # Re-ingest identical alert in restarted service
        reingest_env = self._create_alert_envelope()
        out_reingest = service2.process_domain_alert(reingest_env)

        self.assertEqual(out_reingest.payload["recommendation_id"], rec_id)
        self.assertEqual(out_reingest.payload["status"], RecommendationStatus.APPROVED.value)
        self.assertEqual(service2.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)
        reopened_storage.close()

    def test_multiple_identical_alerts_in_one_batch(self) -> None:
        """Batch containing identical duplicate alerts must deduplicate safely and consistently."""
        service = ApprovalService(storage=self.sqlite_storage)
        batch = [self.alert_data, dict(self.alert_data), dict(self.alert_data)]

        out_env = service.process_domain_alert(batch)
        self.assertIsNotNone(out_env)
        rec_id = out_env.payload["recommendation_id"]

        # Only one recommendation created
        self.assertEqual(len(service.storage.get_all_recommendations()), 1)
        self.assertEqual(service.get_recommendation(rec_id).alert_ids, ["ALT-DEFECT-001"])

    def test_changed_evidence_triggers_invalidation_workflow(self) -> None:
        """Changed evidence follows the invalidation workflow rather than silently replacing."""
        service = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        # Approve recommendation
        self._approve_recommendation(service, rec_id, ev_hash)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)

        # Altered alert evidence arrives with updated confidence
        altered_alert_data = dict(self.alert_data)
        altered_alert_data["confidence"] = 0.99
        altered_alert = DomainAlert.from_dict(altered_alert_data)
        altered_env = self._create_alert_envelope(altered_alert)

        # Process changed evidence
        out_altered = service.process_domain_alert(altered_env)

        # 1. Prior recommendation must have transitioned to INVALIDATED
        prior_rec = service.get_recommendation(rec_id)
        self.assertEqual(prior_rec.status, RecommendationStatus.INVALIDATED.value)

        # 2. Invalidation history must be present
        inv_hist = service.storage.get_invalidation_history(rec_id)
        self.assertEqual(len(inv_hist), 1)
        self.assertEqual(inv_hist[0].original_evidence_hash, ev_hash)

        # 3. New recommendation is generated in Pending Review for human review
        new_rec_id = out_altered.payload["recommendation_id"]
        self.assertNotEqual(new_rec_id, rec_id)
        self.assertEqual(out_altered.payload["status"], RecommendationStatus.PENDING_REVIEW.value)

    def test_no_duplicate_audit_or_approval_records_on_reingestion(self) -> None:
        """Repeated duplicate ingestion must create zero duplicate audit or approval records."""
        service = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)

        audit_count_before = len(service.audit_ledger.entries)
        approvals_count_before = len(service.storage.get_all_approvals())
        self.assertEqual(audit_count_before, 1)
        self.assertEqual(approvals_count_before, 1)

        # Re-ingest 5 times
        for _ in range(5):
            service.process_domain_alert(self._create_alert_envelope())

        self.assertEqual(len(service.audit_ledger.entries), audit_count_before)
        self.assertEqual(len(service.storage.get_all_approvals()), approvals_count_before)

    # -------------------------------------------------------------------------
    # TASK B — AUDIT-M4-03: Invalidation persistence rollback
    # -------------------------------------------------------------------------

    def test_successful_invalidation_persists(self) -> None:
        """Successful invalidation updates recommendation, records invalidation, and logs audit."""
        service = ApprovalService(storage=self.sqlite_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)

        inv_result = service.check_and_apply_invalidation(
            rec_id,
            new_proposed_task="verify equipment",
        )
        self.assertTrue(inv_result.is_invalidated)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.INVALIDATED.value)

        # Storage persistence verified
        stored_rec = self.sqlite_storage.get_recommendation(rec_id)
        self.assertEqual(stored_rec.status, RecommendationStatus.INVALIDATED.value)
        self.assertEqual(len(self.sqlite_storage.get_invalidation_history(rec_id)), 1)
        self.assertEqual(len(self.sqlite_storage.get_audit_entries()), 2)  # Approval + Invalidation

    def test_invalidation_storage_failure_re_raises(self) -> None:
        """Storage failure during invalidation must not be suppressed and must raise."""
        fault_storage = FaultInjectionSQLiteStorage(self.db_path)
        service = ApprovalService(storage=fault_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)

        # Arm fault injection
        fault_storage.fail_record_invalidation = True

        with self.assertRaises(sqlite3.OperationalError) as ctx:
            service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")
        self.assertIn("Simulated disk I/O error", str(ctx.exception))
        fault_storage.close()

    def test_invalidation_restores_previous_recommendation_state(self) -> None:
        """When persistence fails, recommendation in memory must be restored to prior state."""
        fault_storage = FaultInjectionSQLiteStorage(self.db_path)
        service = ApprovalService(storage=fault_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)

        fault_storage.fail_record_invalidation = True

        with self.assertRaises(sqlite3.OperationalError):
            service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")

        # In-memory recommendation must be rolled back to APPROVED
        rec_after = service.get_recommendation(rec_id)
        self.assertEqual(rec_after.status, RecommendationStatus.APPROVED.value)
        fault_storage.close()

    def test_invalidation_removes_audit_entry_on_failure(self) -> None:
        """When persistence fails, newly appended audit entry must be popped from ledger."""
        fault_storage = FaultInjectionSQLiteStorage(self.db_path)
        service = ApprovalService(storage=fault_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)
        audit_len_before = len(service.audit_ledger.entries)
        self.assertEqual(audit_len_before, 1)

        fault_storage.fail_record_invalidation = True

        with self.assertRaises(sqlite3.OperationalError):
            service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")

        # Newly appended entry must be rolled back
        self.assertEqual(len(service.audit_ledger.entries), audit_len_before)
        self.assertEqual(service.audit_ledger.entries[-1].decision, DecisionType.APPROVED.value)
        fault_storage.close()

    def test_invalidation_earlier_audit_entries_remain_intact(self) -> None:
        """Earlier audit entries and cryptographic chain must remain completely intact."""
        fault_storage = FaultInjectionSQLiteStorage(self.db_path)
        service = ApprovalService(storage=fault_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)
        first_entry = service.audit_ledger.entries[0]

        fault_storage.fail_record_invalidation = True

        with self.assertRaises(sqlite3.OperationalError):
            service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")

        # Check first entry unmodified
        self.assertEqual(service.audit_ledger.entries[0].entry_hash, first_entry.entry_hash)

        # Cryptographic chain verification must pass
        ver_result = service.verify_audit()
        self.assertTrue(ver_result.is_valid, f"Audit verification failed: {ver_result.errors}")
        fault_storage.close()

    def test_subsequent_valid_invalidation_succeeds_after_transient_failure(self) -> None:
        """A subsequent valid invalidation succeeds with clean sequence numbers after transient error."""
        fault_storage = FaultInjectionSQLiteStorage(self.db_path)
        service = ApprovalService(storage=fault_storage)
        env = self._create_alert_envelope()
        out_rec = service.process_domain_alert(env)
        rec_id = out_rec.payload["recommendation_id"]
        ev_hash = out_rec.payload["evidence_hash"]

        self._approve_recommendation(service, rec_id, ev_hash)

        # 1. Trigger simulated transient failure
        fault_storage.fail_record_invalidation = True
        with self.assertRaises(sqlite3.OperationalError):
            service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")

        # 2. Clear fault
        fault_storage.fail_record_invalidation = False

        # 3. Retry invalidation
        inv_result = service.check_and_apply_invalidation(rec_id, new_proposed_task="dismiss alert")
        self.assertTrue(inv_result.is_invalidated)
        self.assertEqual(service.get_recommendation(rec_id).status, RecommendationStatus.INVALIDATED.value)

        # 4. Check audit ledger sequence and chain
        entries = service.audit_ledger.entries
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].sequence_number, 1)
        self.assertEqual(entries[0].decision, DecisionType.APPROVED.value)
        self.assertEqual(entries[1].sequence_number, 2)
        self.assertEqual(entries[1].decision, "INVALIDATED")
        self.assertEqual(entries[1].prev_audit_hash, entries[0].entry_hash)

        # Audit ledger verification
        ver_result = service.verify_audit()
        self.assertTrue(ver_result.is_valid, f"Audit verification failed: {ver_result.errors}")
        fault_storage.close()


if __name__ == "__main__":
    unittest.main()

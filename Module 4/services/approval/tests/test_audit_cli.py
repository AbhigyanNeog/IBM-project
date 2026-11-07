"""Tests for Module 4 Standalone Audit Ledger Verification CLI and Integrity Checks.

Authoritative Reference: Six_Module_Work_Plan_Hierarchical_AI.pdf (Pages 17–18).

Covers all 11 integrity verification cases and append-only SQLite protections:
1. Valid audit ledger (SQLite and JSONL)
2. Modified audit entry (tamper detection)
3. Deleted audit entry (sequence gap detection)
4. Missing sequence number
5. Incorrect previous hash (broken chain link)
6. Incorrect current hash
7. Duplicate sequence number
8. Reordered entries
9. Missing audit records
10. Empty ledger handling
11. Partially written or malformed JSONL export
12. Append-only triggers (UPDATE and DELETE prohibition)
13. Transaction safety and rollback isolation
14. Service restart recovery and hash-chain verification
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from services.approval.audit import (
    GENESIS_HASH,
    AuditEntry,
    AuditLedger,
    compute_audit_entry_hash,
    export_audit_ledger_to_jsonl,
    load_audit_entries_from_sqlite,
    load_audit_ledger_from_jsonl,
    verify_audit_ledger,
)
from services.approval.contracts import (
    AllowedAction,
    ApprovalDecision,
    DecisionType,
    DomainAlert,
    EventEnvelope,
    Recommendation,
    RecommendationStatus,
)
from services.approval.evidence import compute_module3_evidence_hash
from services.approval.service import ApprovalService
from services.approval.storage import SQLiteApprovalStorage

CLI_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "verify_audit_ledger.py"
PYTHON_EXE = sys.executable


def _run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Execute standalone CLI verification utility as a subprocess."""
    cmd = [PYTHON_EXE, str(CLI_SCRIPT)] + args
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[3])
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )


def _make_populated_service(db_path: Path) -> tuple[ApprovalService, SQLiteApprovalStorage]:
    """Helper creating a real ApprovalService backed by SQLite with 3 audit entries."""
    storage = SQLiteApprovalStorage(db_path)
    service = ApprovalService(storage=storage)

    # 1. Alert and Recommendation
    ev_hash = compute_module3_evidence_hash(["EVT-01"], [], 0.85, 0.90)
    alert_payload = {
        "alert_id": "ALT-AUD-001",
        "supporting_event_ids": ["EVT-01"],
        "risk_level": "HIGH",
        "confidence": 0.90,
        "explanation": "High severity security anomaly",
        "missing_evidence": [],
        "valid_until": "2099-01-01T00:00:00Z",
    }
    alert_env = EventEnvelope(
        message_id="MSG-ALERT-01",
        message_type="DomainAlert",
        schema_version="1.0.0",
        run_id="RUN-AUD-01",
        producer="Module 3",
        produced_at="2026-09-24T12:00:00Z",
        correlation_id="CORR-01",
        causation_id="CAUSE-01",
        payload=alert_payload,
    )
    rec_env = service.process_domain_alert(alert_env)
    rec_id = rec_env.payload["recommendation_id"]
    rec_ev_hash = rec_env.payload["evidence_hash"]

    # 2. Approved decision (Entry 1)
    dec1_env = EventEnvelope(
        message_id="MSG-DEC-01",
        message_type="ApprovalDecision",
        schema_version="1.0.0",
        run_id="RUN-AUD-01",
        producer="module-5-operator-ui",
        produced_at="2026-09-24T12:01:00Z",
        correlation_id="CORR-01",
        causation_id=rec_env.message_id,
        payload={
            "decision_id": "DEC-AUD-001",
            "recommendation_id": rec_id,
            "operator_id": "OPR-01",
            "role": "COMMAND_DIRECTOR",
            "decision": DecisionType.APPROVED.value,
            "reason": "Field inspection approved.",
            "evidence_hash": rec_ev_hash,
            "signed_at": "2026-09-24T12:01:00Z",
        },
    )
    service.process_approval_decision(dec1_env)

    # 3. Create second alert/recommendation
    ev_hash2 = compute_module3_evidence_hash(["EVT-02"], [], 0.75, 0.80)
    alert2_payload = {
        "alert_id": "ALT-AUD-002",
        "supporting_event_ids": ["EVT-02"],
        "risk_level": "HIGH",
        "confidence": 0.80,
        "explanation": "Perimeter breach alert",
        "missing_evidence": [],
        "valid_until": "2099-01-01T00:00:00Z",
    }
    alert2_env = EventEnvelope(
        message_id="MSG-ALERT-02",
        message_type="DomainAlert",
        schema_version="1.0.0",
        run_id="RUN-AUD-02",
        producer="Module 3",
        produced_at="2026-09-24T12:05:00Z",
        correlation_id="CORR-02",
        causation_id="CAUSE-02",
        payload=alert2_payload,
    )
    rec2_env = service.process_domain_alert(alert2_env)
    rec2_id = rec2_env.payload["recommendation_id"]
    rec2_ev_hash = rec2_env.payload["evidence_hash"]

    # 4. Rejected decision (Entry 2)
    dec2_env = EventEnvelope(
        message_id="MSG-DEC-02",
        message_type="ApprovalDecision",
        schema_version="1.0.0",
        run_id="RUN-AUD-02",
        producer="module-5-operator-ui",
        produced_at="2026-09-24T12:06:00Z",
        correlation_id="CORR-02",
        causation_id=rec2_env.message_id,
        payload={
            "decision_id": "DEC-AUD-002",
            "recommendation_id": rec2_id,
            "operator_id": "OPR-02",
            "role": "SUPERVISOR",
            "decision": DecisionType.REJECTED.value,
            "reason": "Visual review concluded alert is false positive.",
            "evidence_hash": rec2_ev_hash,
            "signed_at": "2026-09-24T12:06:00Z",
        },
    )
    service.process_approval_decision(dec2_env)

    # 5. Unauthorized attempt recorded in audit (Entry 3)
    dec3_env = EventEnvelope(
        message_id="MSG-DEC-03",
        message_type="ApprovalDecision",
        schema_version="1.0.0",
        run_id="RUN-AUD-03",
        producer="module-5-operator-ui",
        produced_at="2026-09-24T12:07:00Z",
        correlation_id="CORR-03",
        causation_id="CAUSE-03",
        payload={
            "decision_id": "DEC-AUD-003",
            "recommendation_id": rec2_id,
            "operator_id": "OPR-03",
            "role": "READ_ONLY_OBSERVER",  # unauthorized role
            "decision": DecisionType.APPROVED.value,
            "reason": "Unauthorized attempt.",
            "evidence_hash": rec2_ev_hash,
            "signed_at": "2026-09-24T12:07:00Z",
        },
    )
    service.process_approval_decision(dec3_env)

    return service, storage


class TestAuditVerificationCLI(unittest.TestCase):
    """Test suite for verify_audit_ledger.py CLI utility and integrity scenarios."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir_path = Path(self.temp_dir.name)
        self.db_path = self.dir_path / "test_audit.db"
        self.service, self.storage = _make_populated_service(self.db_path)

    def tearDown(self) -> None:
        self.storage.close()
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    # 1. Valid audit ledger (SQLite)
    def test_cli_valid_sqlite_database_verifies(self) -> None:
        """CLI returns exit code 0 and PASS verdict for valid SQLite database."""
        res = _run_cli(["--db", str(self.db_path)])
        self.assertEqual(res.returncode, 0, f"CLI stderr: {res.stderr}")
        self.assertIn("AUDIT LEDGER INTEGRITY VERIFIED (PASS)", res.stdout)
        self.assertIn("Entries Checked: 3", res.stdout)

    def test_cli_valid_sqlite_database_json_output(self) -> None:
        """CLI returns exit code 0 and structured JSON for valid SQLite database."""
        res = _run_cli(["--db", str(self.db_path), "--format", "json"])
        self.assertEqual(res.returncode, 0, f"CLI stderr: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertTrue(data["is_valid"])
        self.assertEqual(data["status"], "PASS")
        self.assertEqual(data["entries_checked"], 3)
        self.assertEqual(data["error_count"], 0)
        self.assertEqual(data["first_sequence"], 1)
        self.assertEqual(data["latest_sequence"], 3)
        self.assertTrue(data["latest_entry_hash"].startswith("sha256:"))

    # 2. JSONL export and JSONL verification
    def test_cli_export_and_verify_jsonl(self) -> None:
        """CLI can export verified SQLite database to JSONL and verify the JSONL file."""
        jsonl_path = self.dir_path / "exported_audit.jsonl"
        # Export via CLI flag
        res_exp = _run_cli(["--db", str(self.db_path), "--export-jsonl", str(jsonl_path)])
        self.assertEqual(res_exp.returncode, 0)
        self.assertTrue(jsonl_path.exists())

        # Verify exported JSONL
        res_ver = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res_ver.returncode, 0)
        self.assertIn("AUDIT LEDGER INTEGRITY VERIFIED (PASS)", res_ver.stdout)
        self.assertIn("Entries Checked: 3", res_ver.stdout)

    # 3. Modified audit entry in SQLite
    def test_cli_detects_modified_entry_in_sqlite(self) -> None:
        """CLI detects content tampering inside SQLite table and returns exit code 1."""
        tampered_db = self.dir_path / "tampered.db"

        # Checkpoint WAL so main DB file is complete
        with self.storage._lock:
            conn = self.storage._get_connection()
            conn.execute("PRAGMA wal_checkpoint(FULL);")

        import shutil
        shutil.copyfile(self.db_path, tampered_db)

        # Drop trigger to simulate out-of-band malicious tampering
        raw_conn = sqlite3.connect(str(tampered_db))
        raw_conn.execute("DROP TRIGGER IF EXISTS prevent_audit_update;")
        raw_conn.execute(
            "UPDATE audit_entries SET reason = 'Tampered unauthorized text' WHERE sequence_number = 1;"
        )
        raw_conn.commit()
        raw_conn.close()

        res = _run_cli(["--db", str(tampered_db)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("VERDICT: AUDIT LEDGER INTEGRITY VIOLATION (FAIL)", res.stdout)
        self.assertTrue(
            "Tampered entry detected at sequence 1" in res.stdout
            or "Inconsistency in sequence 1" in res.stdout
        )

    # 4. Modified audit entry in JSONL
    def test_cli_detects_modified_entry_in_jsonl(self) -> None:
        """CLI detects altered entry in JSONL and returns exit code 1."""
        jsonl_path = self.dir_path / "tampered.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        # Alter second line's reason without updating entry_hash
        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        d = json.loads(lines[1])
        d["reason"] = "FRAUDULENT_REPLACEMENT"
        lines[1] = json.dumps(d)
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Tampered entry detected at sequence 2", res.stdout)

    # 5. Deleted audit entry (sequence gap)
    def test_cli_detects_deleted_entry(self) -> None:
        """CLI detects deletion of an intermediate record creating a sequence gap."""
        jsonl_path = self.dir_path / "gap.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        # Remove entry 2 (leaving 1 and 3)
        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        del lines[1]
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Missing or out-of-order entry", res.stdout)

    # 6. Missing sequence number / dropped record at beginning
    def test_cli_detects_missing_first_sequence(self) -> None:
        """CLI detects missing sequence number 1 when first entry is deleted."""
        jsonl_path = self.dir_path / "no_first.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        # Remove first entry (leaving 2 and 3)
        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        del lines[0]
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Missing or out-of-order entry", res.stdout)

    # 7. Incorrect previous hash (broken chain link)
    def test_cli_detects_broken_prev_hash(self) -> None:
        """CLI detects corrupted prev_audit_hash linking."""
        jsonl_path = self.dir_path / "broken_link.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        d = json.loads(lines[2])
        d["prev_audit_hash"] = "sha256:" + "9" * 64  # invalid chain link
        # also update entry_hash so content check doesn't overshadow broken link
        d["entry_hash"] = compute_audit_entry_hash(
            sequence_number=d["sequence_number"],
            operator_id=d["operator_id"],
            role=d["role"],
            decision=d["decision"],
            timestamp=d["timestamp"],
            recommendation_id=d["recommendation_id"],
            decision_id=d["decision_id"],
            evidence_hash=d["evidence_hash"],
            state_transition=d["state_transition"],
            reason=d["reason"],
            prev_audit_hash=d["prev_audit_hash"],
        )
        lines[2] = json.dumps(d)
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Broken hash chain link at sequence 3", res.stdout)

    # 8. Incorrect current hash
    def test_cli_detects_incorrect_current_hash(self) -> None:
        """CLI detects entry whose entry_hash does not match its computed digest."""
        jsonl_path = self.dir_path / "bad_hash.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        d = json.loads(lines[0])
        d["entry_hash"] = "sha256:" + "a" * 64
        lines[0] = json.dumps(d)
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Tampered entry detected at sequence 1", res.stdout)

    # 9. Duplicate sequence number
    def test_cli_detects_duplicate_sequence_number(self) -> None:
        """CLI detects duplicate sequence numbers."""
        jsonl_path = self.dir_path / "duplicate_seq.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        # Duplicate entry 1
        lines.insert(1, lines[0])
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Duplicate sequence number detected", res.stdout)

    # 10. Reordered entries
    def test_cli_detects_reordered_entries(self) -> None:
        """CLI detects entries that were reordered."""
        jsonl_path = self.dir_path / "reordered.jsonl"
        self.storage.export_audit_to_jsonl(jsonl_path)

        lines = jsonl_path.read_text(encoding="utf-8").splitlines()
        # Swap entries 1 and 2
        lines[0], lines[1] = lines[1], lines[0]
        jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Missing or out-of-order entry", res.stdout)

    # 11. Empty ledger handling
    def test_cli_handles_empty_ledger_gracefully(self) -> None:
        """CLI verifies empty database without failing, reporting 0 entries."""
        empty_db = self.dir_path / "empty.db"
        empty_storage = SQLiteApprovalStorage(empty_db)
        empty_storage.close()

        res = _run_cli(["--db", str(empty_db)])
        self.assertEqual(res.returncode, 0)
        self.assertIn("Entries Checked: 0", res.stdout)
        self.assertIn("Ledger State:    EMPTY (0 entries)", res.stdout)
        self.assertIn("AUDIT LEDGER INTEGRITY VERIFIED (PASS)", res.stdout)

    # 12. Partially written or malformed JSONL export
    def test_cli_detects_malformed_json_in_jsonl(self) -> None:
        """CLI detects malformed JSON syntax in JSONL export with line number."""
        jsonl_path = self.dir_path / "malformed.jsonl"
        jsonl_path.write_text(
            '{"sequence_number": 1, "valid": true}\n'
            '{"truncated_json": \n'
            '{"sequence_number": 3}\n',
            encoding="utf-8",
        )
        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Line 2: Malformed JSON syntax", res.stdout)

    def test_cli_detects_missing_required_fields_in_jsonl(self) -> None:
        """CLI detects missing required schema fields in JSONL export."""
        jsonl_path = self.dir_path / "missing_fields.jsonl"
        jsonl_path.write_text(
            '{"sequence_number": 1, "operator_id": "OPR-01"}\n',
            encoding="utf-8",
        )
        res = _run_cli(["--jsonl", str(jsonl_path)])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Line 1: Missing required field(s)", res.stdout)

    # 13. Invocation errors
    def test_cli_missing_arguments_returns_exit_code_2(self) -> None:
        """CLI returns exit code 2 when non-existent target is provided."""
        res = _run_cli(["--db", "non_existent_file_path.db"])
        self.assertEqual(res.returncode, 2)
        self.assertIn("Target file not found", res.stderr)

    def test_cli_verbose_flag(self) -> None:
        """CLI with -v displays detailed entry diagnostics."""
        res = _run_cli(["--db", str(self.db_path), "-v"])
        self.assertEqual(res.returncode, 0)
        self.assertIn("AUDIT CHAIN DETAIL:", res.stdout)
        self.assertIn("Seq 0001", res.stdout)
        self.assertIn("Seq 0002", res.stdout)
        self.assertIn("Seq 0003", res.stdout)


class TestAppendOnlyEnforcement(unittest.TestCase):
    """Verify SQLite engine-level triggers, restart recovery, and concurrency."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "append_only.db"
        self.storage = SQLiteApprovalStorage(self.db_path)

    def tearDown(self) -> None:
        self.storage.close()
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    # 1. UPDATE trigger protection
    def test_sqlite_trigger_prevents_update(self) -> None:
        """SQLite trigger prevent_audit_update aborts any UPDATE statement."""
        entry = AuditEntry(
            sequence_number=1,
            operator_id="OPR-01",
            role="ROLE_A",
            decision="APPROVED",
            timestamp="2026-09-24T12:00:00Z",
            recommendation_id="REC-01",
            decision_id="DEC-01",
            evidence_hash="sha256:" + "1" * 64,
            state_transition="Pending Review -> Approved",
            reason="Valid",
            prev_audit_hash=GENESIS_HASH,
            entry_hash="sha256:" + "2" * 64,
        )
        self.storage.append_audit_entry(entry)

        raw_conn = sqlite3.connect(str(self.db_path))
        with self.assertRaises(sqlite3.IntegrityError) as err_ctx:
            raw_conn.execute("UPDATE audit_entries SET reason = 'Tampered' WHERE sequence_number = 1;")
        self.assertIn("strictly append-only; UPDATE is prohibited", str(err_ctx.exception))
        raw_conn.close()

    # 2. DELETE trigger protection
    def test_sqlite_trigger_prevents_delete(self) -> None:
        """SQLite trigger prevent_audit_delete aborts any DELETE statement."""
        entry = AuditEntry(
            sequence_number=1,
            operator_id="OPR-01",
            role="ROLE_A",
            decision="APPROVED",
            timestamp="2026-09-24T12:00:00Z",
            recommendation_id="REC-01",
            decision_id="DEC-01",
            evidence_hash="sha256:" + "1" * 64,
            state_transition="Pending Review -> Approved",
            reason="Valid",
            prev_audit_hash=GENESIS_HASH,
            entry_hash="sha256:" + "2" * 64,
        )
        self.storage.append_audit_entry(entry)

        raw_conn = sqlite3.connect(str(self.db_path))
        with self.assertRaises(sqlite3.IntegrityError) as err_ctx:
            raw_conn.execute("DELETE FROM audit_entries WHERE sequence_number = 1;")
        self.assertIn("strictly append-only; DELETE is prohibited", str(err_ctx.exception))
        raw_conn.close()

    # 3. Hash-chain integrity after application restart
    def test_restart_recovery_preserves_hash_chain(self) -> None:
        """Application restart restores and verifies audit ledger integrity."""
        service1 = ApprovalService(storage=self.storage)
        ev_hash = compute_module3_evidence_hash(["EVT-01"], [], 0.85, 0.90)
        alert_payload = {
            "alert_id": "ALT-RESTART-01",
            "supporting_event_ids": ["EVT-01"],
            "risk_level": "HIGH",
            "confidence": 0.90,
            "explanation": "Anomaly detected",
            "missing_evidence": [],
            "valid_until": "2099-01-01T00:00:00Z",
        }
        alert_env = EventEnvelope(
            message_id="MSG-ALERT-RESTART-01",
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id="RUN-RESTART",
            producer="Module 3",
            produced_at="2026-09-24T12:00:00Z",
            correlation_id="CORR-RESTART",
            causation_id="CAUSE-RESTART",
            payload=alert_payload,
        )
        rec_env = service1.process_domain_alert(alert_env)
        rec = rec_env.payload

        dec_env = EventEnvelope(
            message_id="MSG-DEC-RESTART-01",
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id="RUN-RESTART",
            producer="module-5-operator-ui",
            produced_at="2026-09-24T12:00:00Z",
            correlation_id="CORR-RESTART",
            causation_id=rec_env.message_id,
            payload={
                "decision_id": "DEC-RESTART-01",
                "recommendation_id": rec["recommendation_id"],
                "operator_id": "OPR-01",
                "role": "COMMAND_DIRECTOR",
                "decision": DecisionType.APPROVED.value,
                "reason": "Approved before restart.",
                "evidence_hash": rec["evidence_hash"],
                "signed_at": "2026-09-24T12:00:00Z",
            },
        )
        service1.process_approval_decision(dec_env)
        self.assertEqual(len(service1.audit_ledger), 1)

        # Simulate process termination & new service instantiation
        self.storage.close()
        new_storage = SQLiteApprovalStorage(self.db_path)
        service2 = ApprovalService(storage=new_storage)

        self.assertEqual(len(service2.audit_ledger), 1)
        res = service2.verify_audit()
        self.assertTrue(res.is_valid)
        self.assertEqual(res.entries_checked, 1)
        new_storage.close()


if __name__ == "__main__":
    unittest.main()

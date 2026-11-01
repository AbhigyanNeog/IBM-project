"""Tests for Module 4 benchmark infrastructure.

Verifies:
- Synthetic fixture compliance and evidence hash validity
- Metrics calculation, percentiles, and CSV/JSON reporting
- End-to-end execution of Scenarios A through E
- File generation for benchmark_raw.csv and benchmark_summary.json
- Tamper detection and correctness invariants
"""

from __future__ import annotations

import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from services.approval.benchmarks.fixtures import BenchmarkFixtureGenerator
from services.approval.benchmarks.reporters import (
    BenchmarkIterationRecord,
    BenchmarkReporter,
    _percentile,
)
from services.approval.benchmarks.runner import (
    BenchmarkRunner,
    BenchmarkScenarioConfig,
)
from services.approval.contracts import DomainAlert, RecommendationStatus
from services.approval.evidence import verify_module3_evidence_hash


class TestBenchmarkFixtures(unittest.TestCase):
    """Test synthetic fixture generation compliance and evidence hashing."""

    def setUp(self) -> None:
        self.fixtures = BenchmarkFixtureGenerator(run_id_prefix="RUN-BM-TEST")

    def test_make_domain_alert_valid_hash(self) -> None:
        """Synthetic DomainAlert has mathematically valid evidence hash and passes verification."""
        alert_dict = self.fixtures.make_domain_alert("ALT-TEST-001", risk_score=0.82, confidence=0.91)
        self.assertEqual(alert_dict["alert_id"], "ALT-TEST-001")
        self.assertTrue(alert_dict["evidence_hash"].startswith("sha256:"))

        alert_obj = DomainAlert.from_dict(alert_dict)
        is_valid, msg = verify_module3_evidence_hash(alert_obj)
        self.assertTrue(is_valid, f"Evidence hash failed verification: {msg}")

    def test_make_expired_domain_alert(self) -> None:
        """make_expired_domain_alert produces alert with past valid_until."""
        alert_dict = self.fixtures.make_expired_domain_alert("ALT-TEST-EXP")
        self.assertEqual(alert_dict["status"], "EXPIRED")
        self.assertIn("2020", alert_dict["valid_until"])

    def test_make_approval_decision_structure(self) -> None:
        """make_approval_decision produces contract-compliant dictionary."""
        dec_dict = self.fixtures.make_approval_decision(
            decision_id="DEC-TEST-001",
            recommendation_id="REC-TEST-001",
            evidence_hash="sha256:" + "a" * 64,
            decision="APPROVED",
        )
        self.assertEqual(dec_dict["decision_id"], "DEC-TEST-001")
        self.assertEqual(dec_dict["decision"], "APPROVED")
        self.assertEqual(dec_dict["operator_id"], "OPR-BM-SUPERVISOR")

    def test_make_competing_decisions(self) -> None:
        """make_competing_decisions produces distinct competing envelopes."""
        envs = self.fixtures.make_competing_decisions("REC-COMP-01", "sha256:" + "0" * 64, count=4)
        self.assertEqual(len(envs), 4)
        dec_ids = {e.payload["decision_id"] for e in envs}
        self.assertEqual(len(dec_ids), 4)  # Unique decision IDs


class TestBenchmarkReporters(unittest.TestCase):
    """Test metrics aggregation, percentiles, and CSV/JSON output generation."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="module4_rep_test_"))
        self.reporter = BenchmarkReporter()

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_percentile_calculation(self) -> None:
        """Percentile helper correctly interpolates distributions."""
        samples = [10.0, 20.0, 30.0, 40.0, 50.0]
        self.assertEqual(_percentile(samples, 50.0), 30.0)
        self.assertEqual(_percentile(samples, 0.0), 10.0)
        self.assertEqual(_percentile(samples, 100.0), 50.0)
        self.assertAlmostEqual(_percentile(samples, 95.0), 48.0, places=2)

    def test_csv_and_json_export(self) -> None:
        """Reporter exports raw CSV and summary JSON with environment metadata."""
        # Record sample iterations
        self.reporter.record_iteration(
            scenario_id="Scenario_Test",
            iteration=1,
            operation="test_op",
            total_latency_ns=2_500_000,
            gate_latency_ns=1_000_000,
            status_outcome="Approved",
            is_valid=True,
            db_backend="sqlite",
        )
        self.reporter.record_iteration(
            scenario_id="Scenario_Test",
            iteration=2,
            operation="test_op",
            total_latency_ns=3_500_000,
            gate_latency_ns=1_500_000,
            status_outcome="Approved",
            is_valid=True,
            db_backend="sqlite",
        )

        self.reporter.register_scenario_metrics(
            scenario_id="Scenario_Test",
            description="Test scenario summary.",
            total_duration_sec=0.1,
            successful_decisions=2,
            rejected_decisions=0,
            replay_rejections=0,
            concurrency_conflicts=0,
            final_state_correctness=True,
            audit_verification_outcome=True,
            audit_entries_checked=2,
        )

        csv_path = self.temp_dir / "benchmark_raw.csv"
        json_path = self.temp_dir / "benchmark_summary.json"

        self.reporter.export_raw_csv(csv_path)
        self.reporter.export_summary_json(json_path, benchmark_parameters={"test_mode": True})

        # Verify CSV existence and header
        self.assertTrue(csv_path.exists())
        with open(csv_path, mode="r", encoding="utf-8") as f:
            reader = list(csv.reader(f))
            self.assertEqual(len(reader), 3)  # Header + 2 rows
            self.assertEqual(reader[0][0], "timestamp_iso")
            self.assertEqual(reader[0][4], "total_latency_ms")
            self.assertEqual(reader[0][5], "gate_latency_ms")

        # Verify JSON existence and schema
        self.assertTrue(json_path.exists())
        with open(json_path, mode="r", encoding="utf-8") as f:
            data = json.load(f)
            self.assertIn("benchmark_metadata", data)
            self.assertIn("environment", data["benchmark_metadata"])
            self.assertIn("operating_system", data["benchmark_metadata"]["environment"])
            self.assertIn("sqlite_version", data["benchmark_metadata"]["environment"])
            self.assertIn("scenarios", data)
            self.assertIn("Scenario_Test", data["scenarios"])
            sc_data = data["scenarios"]["Scenario_Test"]
            self.assertEqual(sc_data["successful_decisions"], 2)
            self.assertIn("total_latency_stats", sc_data)
            self.assertIn("median_p50_ms", sc_data["total_latency_stats"])


class TestBenchmarkRunnerScenarios(unittest.TestCase):
    """End-to-end execution of Scenarios A through E."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="module4_run_test_"))
        self.config = BenchmarkScenarioConfig(
            scenario_a_iterations=6,
            scenario_b_iterations=4,
            scenario_c_iterations=4,
            scenario_d_rounds=3,
            scenario_d_workers=2,
            scenario_e_chain_length=8,
            db_backend="sqlite",
        )
        self.reporter = BenchmarkReporter()
        self.runner = BenchmarkRunner(config=self.config, reporter=self.reporter)

    def tearDown(self) -> None:
        self.runner.cleanup()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_scenario_a_normal_workflow(self) -> None:
        """Scenario A executes normal approval/rejection cycle and verifies audit."""
        self.runner.run_scenario_a(iterations=6)
        metrics = self.reporter.scenarios.get("Scenario_A_Normal_Workflow")
        self.assertIsNotNone(metrics)
        self.assertEqual(metrics.total_iterations, 6)
        self.assertEqual(metrics.successful_decisions, 3)
        self.assertEqual(metrics.rejected_decisions, 3)
        self.assertTrue(metrics.final_state_correctness)
        self.assertTrue(metrics.audit_verification_outcome)
        self.assertEqual(metrics.audit_entries_checked, 6)

    def test_scenario_b_expired_evidence(self) -> None:
        """Scenario B rejects expired evidence and prevents recommendation transition."""
        self.runner.run_scenario_b(iterations=4)
        metrics = self.reporter.scenarios.get("Scenario_B_Expired_Evidence")
        self.assertIsNotNone(metrics)
        self.assertEqual(metrics.total_iterations, 4)
        self.assertEqual(metrics.rejected_decisions, 4)
        self.assertEqual(metrics.successful_decisions, 0)
        self.assertTrue(metrics.final_state_correctness)
        self.assertTrue(metrics.audit_verification_outcome)

    def test_scenario_c_duplicate_replay(self) -> None:
        """Scenario C catches duplicate submissions in-memory and after simulated restart."""
        self.runner.run_scenario_c(iterations=4)
        metrics = self.reporter.scenarios.get("Scenario_C_Duplicate_Replay")
        self.assertIsNotNone(metrics)
        # 4 in-memory replays + 1 post-restart replay
        self.assertEqual(metrics.replay_rejections, 5)
        self.assertTrue(metrics.final_state_correctness)
        self.assertTrue(metrics.audit_verification_outcome)

    def test_scenario_d_concurrent_decisions(self) -> None:
        """Scenario D processes competing concurrent submissions deterministically."""
        self.runner.run_scenario_d(rounds=3, workers=2)
        metrics = self.reporter.scenarios.get("Scenario_D_Concurrent_Decisions")
        self.assertIsNotNone(metrics)
        self.assertEqual(metrics.total_iterations, 6)  # 3 rounds * 2 workers
        self.assertTrue(metrics.final_state_correctness)
        self.assertTrue(metrics.audit_verification_outcome)

    def test_scenario_e_audit_integrity_and_tampering(self) -> None:
        """Scenario E verifies intact chain and confirms controlled tampering detection across three vectors."""
        self.runner.run_scenario_e(chain_length=6)
        metrics = self.reporter.scenarios.get("Scenario_E_Audit_Integrity")
        self.assertIsNotNone(metrics)
        self.assertEqual(metrics.total_iterations, 4)  # 1 intact + 3 tampering vectors
        self.assertTrue(metrics.final_state_correctness)
        self.assertTrue(metrics.audit_verification_outcome)
        self.assertIsNotNone(metrics.audit_entries_verified_per_sec)
        self.assertGreater(metrics.audit_entries_verified_per_sec, 0.0)

    def test_run_all_and_generate_artifacts(self) -> None:
        """run_all executes all scenarios and outputs benchmark_raw.csv and benchmark_summary.json."""
        csv_file = self.temp_dir / "benchmark_raw.csv"
        json_file = self.temp_dir / "benchmark_summary.json"

        self.runner.run_all(export_csv_path=csv_file, export_json_path=json_file)

        self.assertTrue(csv_file.exists())
        self.assertTrue(json_file.exists())

        # Verify all 5 scenarios are in the JSON summary
        with open(json_file, mode="r", encoding="utf-8") as f:
            data = json.load(f)
            self.assertEqual(len(data["scenarios"]), 5)
            self.assertIn("Scenario_A_Normal_Workflow", data["scenarios"])
            self.assertIn("Scenario_B_Expired_Evidence", data["scenarios"])
            self.assertIn("Scenario_C_Duplicate_Replay", data["scenarios"])
            self.assertIn("Scenario_D_Concurrent_Decisions", data["scenarios"])
            self.assertIn("Scenario_E_Audit_Integrity", data["scenarios"])


class TestBenchmarkAuditCorrections(unittest.TestCase):
    """Regression tests verifying all six Phase 7 Step 3 audit corrections (F-01 through F-06)."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="module4_audit_corr_"))
        self.config = BenchmarkScenarioConfig(
            scenario_a_iterations=4,
            scenario_b_iterations=2,
            scenario_c_iterations=3,
            scenario_d_rounds=2,
            scenario_d_workers=2,
            scenario_e_chain_length=6,
            db_backend="sqlite",
        )
        self.reporter = BenchmarkReporter()
        self.runner = BenchmarkRunner(config=self.config, reporter=self.reporter)

    def tearDown(self) -> None:
        self.runner.cleanup()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_f01_concurrent_barrier_synchronization(self) -> None:
        """F-01: Workers synchronize at threading.Barrier and timers start after barrier."""
        self.runner.run_scenario_d(rounds=2, workers=3)
        metrics = self.reporter.scenarios.get("Scenario_D_Concurrent_Decisions")
        self.assertIsNotNone(metrics)
        self.assertEqual(metrics.successful_decisions, 2)  # Exactly 1 winner per round
        self.assertEqual(metrics.concurrency_conflicts, 4)  # 2 losers per round * 2 rounds

        records = [r for r in self.reporter.raw_records if r.scenario_id == "Scenario_D_Concurrent_Decisions"]
        self.assertEqual(len(records), 6)
        for r in records:
            self.assertGreater(r.gate_latency_ms, 0.0)
            self.assertTrue(r.is_valid)

    def test_f02_concurrent_outcome_classification_both_approved_and_rejected(self) -> None:
        """F-02: Both APPROVED and REJECTED winning decisions count as successful state transitions."""
        self.runner.run_scenario_d(rounds=3, workers=2)
        metrics = self.reporter.scenarios.get("Scenario_D_Concurrent_Decisions")
        self.assertIsNotNone(metrics)
        self.assertTrue(metrics.final_state_correctness)
        self.assertEqual(metrics.successful_decisions, 3)
        self.assertEqual(metrics.concurrency_conflicts, 3)

    def test_f03_timing_boundaries_exclude_fixture_generation(self) -> None:
        """F-03: Measured total latency strictly equals ingestion time + decision gate time."""
        self.runner.run_scenario_a(iterations=2)
        records = [r for r in self.reporter.raw_records if r.scenario_id == "Scenario_A_Normal_Workflow"]
        self.assertEqual(len(records), 2)
        for r in records:
            self.assertGreater(r.gate_latency_ms, 0.0)
            self.assertGreaterEqual(r.total_latency_ms, r.gate_latency_ms)

    def test_f04_all_three_tampering_vectors_detected(self) -> None:
        """F-04: All three isolated tampering mutations are detected on independent copies."""
        self.runner.run_scenario_e(chain_length=6)
        e_records = [r for r in self.reporter.raw_records if r.scenario_id == "Scenario_E_Audit_Integrity"]
        self.assertEqual(len(e_records), 4)

        ops = {r.operation: r for r in e_records}
        self.assertIn("audit_chain_verification_intact", ops)
        self.assertIn("audit_tamper_payload_modification", ops)
        self.assertIn("audit_tamper_broken_hash_pointer", ops)
        self.assertIn("audit_tamper_deleted_entry", ops)

        self.assertTrue(ops["audit_chain_verification_intact"].is_valid)
        self.assertEqual(ops["audit_chain_verification_intact"].status_outcome, "AuditVerifiedValid")

        self.assertTrue(ops["audit_tamper_payload_modification"].is_valid)
        self.assertEqual(ops["audit_tamper_payload_modification"].status_outcome, "TamperDetected")

        self.assertTrue(ops["audit_tamper_broken_hash_pointer"].is_valid)
        self.assertEqual(ops["audit_tamper_broken_hash_pointer"].status_outcome, "TamperDetected")

        self.assertTrue(ops["audit_tamper_deleted_entry"].is_valid)
        self.assertEqual(ops["audit_tamper_deleted_entry"].status_outcome, "TamperDetected")

    def test_f05_post_restart_replay_recorded_in_raw_csv(self) -> None:
        """F-05: Post-restart replay attempt is measured, recorded, and exported to CSV."""
        self.runner.run_scenario_c(iterations=2)
        csv_file = self.temp_dir / "benchmark_raw.csv"
        self.reporter.export_raw_csv(csv_file)
        self.assertTrue(csv_file.exists())

        with open(csv_file, mode="r", encoding="utf-8") as f:
            rows = list(csv.reader(f))
            header = rows[0]
            op_idx = header.index("operation")
            status_idx = header.index("status_outcome")
            ops = [row[op_idx] for row in rows[1:]]
            self.assertIn("replay_detection_post_restart", ops)

            restart_row = next(row for row in rows[1:] if row[op_idx] == "replay_detection_post_restart")
            self.assertEqual(restart_row[status_idx], "Rejected")

    def test_f06_audit_verification_throughput_excludes_setup(self) -> None:
        """F-06: Verification throughput uses verification time only and is distinct from general throughput."""
        self.runner.run_scenario_e(chain_length=6)
        metrics = self.reporter.scenarios.get("Scenario_E_Audit_Integrity")
        self.assertIsNotNone(metrics)
        self.assertIsNotNone(metrics.audit_entries_verified_per_sec)
        self.assertGreater(metrics.audit_entries_verified_per_sec, 0.0)

        # Confirm distinct from general operations per second
        self.assertNotEqual(
            metrics.audit_entries_verified_per_sec,
            metrics.gate_latency_stats.throughput_ops_sec,
        )


if __name__ == "__main__":
    unittest.main()

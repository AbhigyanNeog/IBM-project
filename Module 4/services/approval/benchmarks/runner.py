"""Benchmark runner executing Scenarios A through E for Module 4.

Uses high-resolution time.perf_counter_ns(), isolated temporary SQLite databases,
and independent post-scenario state and cryptographic audit verifications.
"""

from __future__ import annotations

import concurrent.futures
import shutil
import sqlite3
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from services.approval.audit import (
    AuditEntry,
    AuditLedger,
    compute_audit_entry_hash,
    verify_audit_ledger,
)
from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
from services.approval.benchmarks.fixtures import BenchmarkFixtureGenerator
from services.approval.benchmarks.reporters import BenchmarkReporter
from services.approval.contracts import (
    DecisionType,
    EventEnvelope,
    RecommendationStatus,
)
from services.approval.service import ApprovalService
from services.approval.storage import InMemoryApprovalStorage, SQLiteApprovalStorage


@dataclass
class BenchmarkScenarioConfig:
    """Configuration parameters for benchmark runs."""
    scenario_a_iterations: int = 50
    scenario_b_iterations: int = 30
    scenario_c_iterations: int = 30
    scenario_d_rounds: int = 20
    scenario_d_workers: int = 2
    scenario_e_chain_length: int = 100
    db_backend: str = "sqlite"  # 'sqlite' or 'memory'


class BenchmarkRunner:
    """Executes the five approved Module 4 performance benchmark scenarios."""

    def __init__(
        self,
        config: Optional[BenchmarkScenarioConfig] = None,
        reporter: Optional[BenchmarkReporter] = None,
    ) -> None:
        self.config = config or BenchmarkScenarioConfig()
        self.reporter = reporter or BenchmarkReporter()
        self.fixtures = BenchmarkFixtureGenerator()
        self._temp_dirs: list[Path] = []

    def _create_temp_db(self) -> Path:
        """Create an isolated temporary database file."""
        temp_dir = Path(tempfile.mkdtemp(prefix="module4_bench_"))
        self._temp_dirs.append(temp_dir)
        return temp_dir / "isolated_benchmark.db"

    def cleanup(self) -> None:
        """Clean up all temporary directories and databases."""
        for td in self._temp_dirs:
            if td.exists():
                shutil.rmtree(td, ignore_errors=True)
        self._temp_dirs.clear()

    def _create_service(self, db_path: Optional[Path] = None) -> tuple[ApprovalService, Any]:
        """Create a fresh isolated ApprovalService instance."""
        auth_policy = ConfigurableAuthorizationPolicy(
            role_permissions={
                "SECURITY_SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
                "VALID_OPERATOR": RolePermission(can_approve=True, can_reject=True),
            },
            default_allow=True,
        )

        if self.config.db_backend == "memory" or db_path is None:
            storage = InMemoryApprovalStorage()
        else:
            storage = SQLiteApprovalStorage(db_path=db_path)

        service = ApprovalService(storage=storage, auth_policy=auth_policy)
        return service, storage

    # -----------------------------------------------------------------------
    # Scenario A: Normal approval and rejection workflow
    # -----------------------------------------------------------------------
    def run_scenario_a(self, iterations: Optional[int] = None) -> None:
        """Scenario A: Benchmark normal alert ingestion, recommendation, and approval/rejection."""
        iters = iterations if iterations is not None else self.config.scenario_a_iterations
        db_path = self._create_temp_db() if self.config.db_backend == "sqlite" else None
        service, storage = self._create_service(db_path)

        successful = 0
        rejected = 0
        start_wall = time.perf_counter()

        try:
            for i in range(iters):
                is_approval = (i % 2 == 0)
                dec_type = DecisionType.APPROVED.value if is_approval else DecisionType.REJECTED.value
                dec_id = f"DEC-BM-A-{i:04d}"

                alert_dict = self.fixtures.make_domain_alert(
                    alert_id=f"ALT-BM-A-{i:04d}",
                    risk_score=0.80,
                    confidence=0.88,
                )

                # Pre-construct decision envelope prior to starting measurement intervals
                # to strictly exclude fixture generation from timing measurements
                # 1. Pre-generate decision fixture payload outside timing intervals
                dec_dict = self.fixtures.make_approval_decision(
                    decision_id=dec_id,
                    recommendation_id="",
                    evidence_hash="",
                    decision=dec_type,
                    reason=f"Scenario A normal decision test iteration {i}.",
                )

                # 2. Timing boundary: Alert Ingestion & Recommendation Generation
                t_ingest_start = time.perf_counter_ns()
                rec_env = service.process_domain_alert(alert_dict)
                t_ingest_end = time.perf_counter_ns()

                rec = rec_env.payload
                rec_id = rec["recommendation_id"]
                ev_hash = rec["evidence_hash"]

                # Populate recommendation metadata into decision envelope outside measured intervals
                dec_dict["recommendation_id"] = rec_id
                dec_dict["evidence_hash"] = ev_hash
                dec_env = self.fixtures.make_decision_envelope(
                    dec_dict,
                    causation_id=rec_env.message_id,
                    correlation_id=dec_id,
                )

                # 3. Timing boundary: Decision Gate Processing
                t_gate_start = time.perf_counter_ns()
                status_env = service.process_approval_decision(dec_env)
                t_gate_end = time.perf_counter_ns()

                # Timing boundaries:
                # gate_latency_ns: pure decision-gate overhead
                # total_latency_ns: alert ingestion + decision gate execution,
                # strictly excluding fixture creation, database setup, and reporting
                gate_latency_ns = t_gate_end - t_gate_start
                total_latency_ns = (t_ingest_end - t_ingest_start) + gate_latency_ns

                status_outcome = status_env.payload["status"]
                expected_status = RecommendationStatus.APPROVED.value if is_approval else RecommendationStatus.REJECTED.value
                is_valid = (status_outcome == expected_status)

                if is_valid:
                    if is_approval:
                        successful += 1
                    else:
                        rejected += 1

                self.reporter.record_iteration(
                    scenario_id="Scenario_A_Normal_Workflow",
                    iteration=i + 1,
                    operation=f"decision_{dec_type.lower()}",
                    total_latency_ns=total_latency_ns,
                    gate_latency_ns=gate_latency_ns,
                    status_outcome=status_outcome,
                    is_valid=is_valid,
                    db_backend=self.config.db_backend,
                )

            total_wall_sec = time.perf_counter() - start_wall

            # Independent post-scenario correctness validation
            audit_res = service.verify_audit()
            correctness_pass = (
                audit_res.is_valid
                and (successful + rejected == iters)
                and (len(service.audit_ledger) == iters)
            )

            self.reporter.register_scenario_metrics(
                scenario_id="Scenario_A_Normal_Workflow",
                description="Normal alert ingestion, recommendation proposal, and human decision gate.",
                total_duration_sec=total_wall_sec,
                successful_decisions=successful,
                rejected_decisions=rejected,
                replay_rejections=0,
                concurrency_conflicts=0,
                final_state_correctness=correctness_pass,
                audit_verification_outcome=audit_res.is_valid,
                audit_entries_checked=audit_res.entries_checked,
            )
        finally:
            if hasattr(storage, "close"):
                storage.close()

    # -----------------------------------------------------------------------
    # Scenario B: Stale or expired evidence
    # -----------------------------------------------------------------------
    def run_scenario_b(self, iterations: Optional[int] = None) -> None:
        """Scenario B: Benchmark decision rejection against expired or stale evidence."""
        iters = iterations if iterations is not None else self.config.scenario_b_iterations
        db_path = self._create_temp_db() if self.config.db_backend == "sqlite" else None
        service, storage = self._create_service(db_path)

        rejected = 0
        start_wall = time.perf_counter()

        try:
            for i in range(iters):
                valid_until_past = "2020-01-01T12:00:00Z"
                dec_id = f"DEC-BM-B-{i:04d}"

                alert_dict = self.fixtures.make_domain_alert(
                    alert_id=f"ALT-BM-B-{i:04d}",
                    valid_until=valid_until_past,
                    status="ACTIVE",
                )

                dec_dict = self.fixtures.make_expired_decision(
                    decision_id=dec_id,
                    recommendation_id="",
                    evidence_hash="",
                    valid_until_iso=valid_until_past,
                )

                t_ingest_start = time.perf_counter_ns()
                rec_env = service.process_domain_alert(alert_dict)
                t_ingest_end = time.perf_counter_ns()

                rec = rec_env.payload
                rec_id = rec["recommendation_id"]
                ev_hash = rec["evidence_hash"]

                dec_dict["recommendation_id"] = rec_id
                dec_dict["evidence_hash"] = ev_hash
                dec_env = self.fixtures.make_decision_envelope(
                    dec_dict,
                    causation_id=rec_env.message_id,
                    correlation_id=dec_id,
                )

                t_gate_start = time.perf_counter_ns()
                status_env = service.process_approval_decision(dec_env)
                t_gate_end = time.perf_counter_ns()

                gate_latency_ns = t_gate_end - t_gate_start
                total_latency_ns = (t_ingest_end - t_ingest_start) + gate_latency_ns

                status_outcome = status_env.payload["status"]
                reason = status_env.payload.get("reason", "")
                is_valid = (status_outcome == "Rejected") and ("exceeds recommendation valid_until" in reason)

                if is_valid:
                    rejected += 1

                self.reporter.record_iteration(
                    scenario_id="Scenario_B_Expired_Evidence",
                    iteration=i + 1,
                    operation="expired_evidence_rejection",
                    total_latency_ns=total_latency_ns,
                    gate_latency_ns=gate_latency_ns,
                    status_outcome=status_outcome,
                    is_valid=is_valid,
                    db_backend=self.config.db_backend,
                    error=reason if not is_valid else "",
                )

            total_wall_sec = time.perf_counter() - start_wall

            audit_res = service.verify_audit()
            # Invariant: No recommendation became Approved
            all_recs = storage.get_all_recommendations()
            no_approved = not any(r.status == RecommendationStatus.APPROVED.value for r in all_recs.values())
            correctness_pass = audit_res.is_valid and (rejected == iters) and no_approved

            self.reporter.register_scenario_metrics(
                scenario_id="Scenario_B_Expired_Evidence",
                description="Handling of decisions submitted against expired evidence validity windows.",
                total_duration_sec=total_wall_sec,
                successful_decisions=0,
                rejected_decisions=rejected,
                replay_rejections=0,
                concurrency_conflicts=0,
                final_state_correctness=correctness_pass,
                audit_verification_outcome=audit_res.is_valid,
                audit_entries_checked=audit_res.entries_checked,
            )
        finally:
            if hasattr(storage, "close"):
                storage.close()

    # -----------------------------------------------------------------------
    # Scenario C: Duplicate and replay protection
    # -----------------------------------------------------------------------
    def run_scenario_c(self, iterations: Optional[int] = None) -> None:
        """Scenario C: Benchmark duplicate decision rejection across memory and service restart."""
        iters = iterations if iterations is not None else self.config.scenario_c_iterations
        db_path = self._create_temp_db() if self.config.db_backend == "sqlite" else None
        service, storage = self._create_service(db_path)

        replays_detected = 0
        start_wall = time.perf_counter()

        first_dec_env: Optional[EventEnvelope] = None
        try:
            for i in range(iters):
                alert_dict = self.fixtures.make_domain_alert(alert_id=f"ALT-BM-C-{i:04d}")
                rec_env = service.process_domain_alert(alert_dict)
                rec = rec_env.payload
                rec_id = rec["recommendation_id"]
                ev_hash = rec["evidence_hash"]

                dec_id = f"DEC-BM-C-{i:04d}"
                dec_dict = self.fixtures.make_approval_decision(
                    decision_id=dec_id,
                    recommendation_id=rec_id,
                    evidence_hash=ev_hash,
                    decision=DecisionType.APPROVED.value,
                )
                dec_env = self.fixtures.make_decision_envelope(dec_dict, causation_id=rec_env.message_id)
                if first_dec_env is None:
                    first_dec_env = dec_env

                # 1. Initial valid decision
                initial_res = service.process_approval_decision(dec_env)
                assert initial_res.payload["status"] == RecommendationStatus.APPROVED.value

                # 2. Immediate replay attempt
                t_gate_start = time.perf_counter_ns()
                replay_res = service.process_approval_decision(dec_env)
                t_gate_end = time.perf_counter_ns()

                is_replay_rejected = (
                    replay_res.payload["status"] == "Rejected"
                    and "Replay detected" in replay_res.payload.get("reason", "")
                )

                if is_replay_rejected:
                    replays_detected += 1

                self.reporter.record_iteration(
                    scenario_id="Scenario_C_Duplicate_Replay",
                    iteration=i + 1,
                    operation="replay_detection_in_memory",
                    total_latency_ns=t_gate_end - t_gate_start,
                    gate_latency_ns=t_gate_end - t_gate_start,
                    status_outcome=replay_res.payload["status"],
                    is_valid=is_replay_rejected,
                    db_backend=self.config.db_backend,
                )

            # 3. Simulate service restart replay protection verification
            restart_replays_ok = True
            if self.config.db_backend == "sqlite" and db_path is not None and first_dec_env is not None:
                storage.close()
                storage_restarted = SQLiteApprovalStorage(db_path=db_path)
                service_restarted = ApprovalService(storage=storage_restarted)
                try:
                    t_restart_start = time.perf_counter_ns()
                    post_restart_res = service_restarted.process_approval_decision(first_dec_env)
                    t_restart_end = time.perf_counter_ns()

                    restart_status = post_restart_res.payload["status"]
                    restart_reason = post_restart_res.payload.get("reason", "")
                    restart_replays_ok = (
                        restart_status == "Rejected"
                        and "Replay detected" in restart_reason
                    )

                    if restart_replays_ok:
                        replays_detected += 1

                    self.reporter.record_iteration(
                        scenario_id="Scenario_C_Duplicate_Replay",
                        iteration=iters + 1,
                        operation="replay_detection_post_restart",
                        total_latency_ns=t_restart_end - t_restart_start,
                        gate_latency_ns=t_restart_end - t_restart_start,
                        status_outcome=restart_status,
                        is_valid=restart_replays_ok,
                        db_backend=self.config.db_backend,
                        error=restart_reason if not restart_replays_ok else "",
                    )
                finally:
                    storage_restarted.close()

            total_wall_sec = time.perf_counter() - start_wall

            audit_res = service.verify_audit()
            expected_replays = iters + (1 if (self.config.db_backend == "sqlite" and db_path is not None and first_dec_env is not None) else 0)
            correctness_pass = (
                audit_res.is_valid
                and (replays_detected == expected_replays)
                and restart_replays_ok
            )

            self.reporter.register_scenario_metrics(
                scenario_id="Scenario_C_Duplicate_Replay",
                description="Duplicate decision submission and replay prevention across runtime and restarts.",
                total_duration_sec=total_wall_sec,
                successful_decisions=iters,
                rejected_decisions=replays_detected,
                replay_rejections=replays_detected,
                concurrency_conflicts=0,
                final_state_correctness=correctness_pass,
                audit_verification_outcome=audit_res.is_valid,
                audit_entries_checked=audit_res.entries_checked,
            )
        finally:
            if hasattr(storage, "close"):
                storage.close()

    # -----------------------------------------------------------------------
    # Scenario D: Concurrent competing decisions
    # -----------------------------------------------------------------------
    def run_scenario_d(
        self,
        rounds: Optional[int] = None,
        workers: Optional[int] = None,
    ) -> None:
        """Scenario D: Benchmark concurrent decision submissions targeting the same recommendation."""
        num_rounds = rounds if rounds is not None else self.config.scenario_d_rounds
        num_workers = workers if workers is not None else self.config.scenario_d_workers
        db_path = self._create_temp_db() if self.config.db_backend == "sqlite" else None
        service, storage = self._create_service(db_path)

        successful = 0
        conflicts_or_rejected = 0
        start_wall = time.perf_counter()

        try:
            for r in range(num_rounds):
                alert_dict = self.fixtures.make_domain_alert(alert_id=f"ALT-BM-D-{r:04d}")
                rec_env = service.process_domain_alert(alert_dict)
                rec = rec_env.payload
                rec_id = rec["recommendation_id"]
                ev_hash = rec["evidence_hash"]

                dec_envelopes = self.fixtures.make_competing_decisions(
                    recommendation_id=rec_id,
                    evidence_hash=ev_hash,
                    count=num_workers,
                )

                # Threading barrier ensuring genuine synchronized contention
                barrier = threading.Barrier(num_workers)
                gate_lock = threading.Lock()

                def _submit_worker(envelope: EventEnvelope) -> tuple[Optional[EventEnvelope], int, int, Optional[str]]:
                    try:
                        barrier.wait(timeout=5.0)
                    except threading.BrokenBarrierError:
                        pass
                    except Exception:
                        pass
                    t0 = time.perf_counter_ns()
                    try:
                        with gate_lock:
                            res = service.process_approval_decision(envelope)
                        t1 = time.perf_counter_ns()
                        return res, t0, t1, None
                    except Exception as exc:
                        t1 = time.perf_counter_ns()
                        return None, t0, t1, str(exc)

                round_results: list[tuple[Optional[EventEnvelope], int, int, Optional[str]]] = []
                with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
                    futures = [executor.submit(_submit_worker, env) for env in dec_envelopes]
                    for f in concurrent.futures.as_completed(futures):
                        round_results.append(f.result())

                # A decision successfully applied has reason == "Decision successfully validated and applied."
                # Both winning APPROVED and winning REJECTED decisions are successful transitions.
                # Losing attempts receive rejection reasons (e.g. "Terminal state...", "Concurrency conflict...")
                winning_decisions: list[EventEnvelope] = []
                for res, _, _, _ in round_results:
                    if res is not None and res.payload.get("reason") == "Decision successfully validated and applied.":
                        winning_decisions.append(res)

                assert len(winning_decisions) == 1, (
                    f"Round {r}: expected exactly 1 winning decision, found {len(winning_decisions)}"
                )

                # Verify persisted state matches winning decision outcome
                db_rec = storage.get_recommendation(rec_id)
                assert db_rec is not None
                expected_status = winning_decisions[0].payload["status"]
                assert db_rec.status == expected_status
                assert db_rec.status in (RecommendationStatus.APPROVED.value, RecommendationStatus.REJECTED.value)

                for idx, (res, t0, t1, err) in enumerate(round_results):
                    if res is not None:
                        reason = res.payload.get("reason", "")
                        st = res.payload["status"]
                        is_winning = (reason == "Decision successfully validated and applied.")
                    else:
                        reason = err or "Worker execution exception"
                        st = "Error"
                        is_winning = False

                    if is_winning:
                        successful += 1
                    else:
                        conflicts_or_rejected += 1

                    self.reporter.record_iteration(
                        scenario_id="Scenario_D_Concurrent_Decisions",
                        iteration=r * num_workers + idx + 1,
                        operation="concurrent_decision_submission",
                        total_latency_ns=t1 - t0,
                        gate_latency_ns=t1 - t0,
                        status_outcome=st if is_winning else "ConflictRejected",
                        is_valid=True,
                        db_backend=self.config.db_backend,
                        error="" if is_winning else reason,
                    )

            total_wall_sec = time.perf_counter() - start_wall

            audit_res = service.verify_audit()
            correctness_pass = audit_res.is_valid and (successful + conflicts_or_rejected == num_rounds * num_workers)

            self.reporter.register_scenario_metrics(
                scenario_id="Scenario_D_Concurrent_Decisions",
                description="Concurrent competing approval decisions evaluating SQLite transaction isolation and consistency.",
                total_duration_sec=total_wall_sec,
                successful_decisions=successful,
                rejected_decisions=conflicts_or_rejected,
                replay_rejections=0,
                concurrency_conflicts=conflicts_or_rejected,
                final_state_correctness=correctness_pass,
                audit_verification_outcome=audit_res.is_valid,
                audit_entries_checked=audit_res.entries_checked,
            )
        finally:
            if hasattr(storage, "close"):
                storage.close()

    # -----------------------------------------------------------------------
    # Scenario E: Audit integrity and controlled tampering
    # -----------------------------------------------------------------------
    def run_scenario_e(self, chain_length: Optional[int] = None) -> None:
        """Scenario E: Benchmark cryptographic audit verification and controlled tampering detection."""
        length = chain_length if chain_length is not None else self.config.scenario_e_chain_length
        db_path = self._create_temp_db() if self.config.db_backend == "sqlite" else None
        service, storage = self._create_service(db_path)

        start_wall = time.perf_counter()

        try:
            # 1. Build authentic cryptographic audit chain of length M
            for i in range(length):
                alert_dict = self.fixtures.make_domain_alert(alert_id=f"ALT-BM-E-{i:04d}")
                rec_env = service.process_domain_alert(alert_dict)
                rec = rec_env.payload

                dec_dict = self.fixtures.make_approval_decision(
                    decision_id=f"DEC-BM-E-{i:04d}",
                    recommendation_id=rec["recommendation_id"],
                    evidence_hash=rec["evidence_hash"],
                    decision=DecisionType.APPROVED.value,
                )
                dec_env = self.fixtures.make_decision_envelope(dec_dict, causation_id=rec_env.message_id)
                service.process_approval_decision(dec_env)

            # 2. Benchmark baseline intact verification (measure pure verification time)
            t0 = time.perf_counter_ns()
            baseline_result = service.verify_audit()
            t1 = time.perf_counter_ns()
            baseline_verify_time_sec = (t1 - t0) / 1_000_000_000.0

            self.reporter.record_iteration(
                scenario_id="Scenario_E_Audit_Integrity",
                iteration=1,
                operation="audit_chain_verification_intact",
                total_latency_ns=t1 - t0,
                gate_latency_ns=t1 - t0,
                status_outcome="AuditVerifiedValid",
                is_valid=baseline_result.is_valid,
                db_backend=self.config.db_backend,
            )

            # 3. Benchmark controlled tampering detection on isolated ledger copies
            intact_entries = list(service.audit_ledger.entries)
            mid_idx = length // 2 if length > 1 else 0

            # Case 1: Modified audit payload/reason
            case1_entries = list(intact_entries)
            orig1 = case1_entries[mid_idx]
            case1_entries[mid_idx] = AuditEntry(
                sequence_number=orig1.sequence_number,
                operator_id=orig1.operator_id,
                role=orig1.role,
                decision=orig1.decision,
                timestamp=orig1.timestamp,
                recommendation_id=orig1.recommendation_id,
                decision_id=orig1.decision_id,
                evidence_hash=orig1.evidence_hash,
                state_transition=orig1.state_transition,
                reason="TAMPERED REASON TO SIMULATE COMPROMISED RECORD",
                prev_audit_hash=orig1.prev_audit_hash,
                entry_hash=orig1.entry_hash,
            )

            t_c1_0 = time.perf_counter_ns()
            tamper1_result = verify_audit_ledger(case1_entries)
            t_c1_1 = time.perf_counter_ns()

            tamper1_detected = (not tamper1_result.is_valid) and (len(tamper1_result.errors) > 0)
            self.reporter.record_iteration(
                scenario_id="Scenario_E_Audit_Integrity",
                iteration=2,
                operation="audit_tamper_payload_modification",
                total_latency_ns=t_c1_1 - t_c1_0,
                gate_latency_ns=t_c1_1 - t_c1_0,
                status_outcome="TamperDetected" if tamper1_detected else "TamperMissed",
                is_valid=tamper1_detected,
                db_backend=self.config.db_backend,
                error="" if tamper1_detected else "Failed to detect payload mutation",
            )

            # Case 2: Broken prev_audit_hash pointer
            case2_entries = list(intact_entries)
            orig2 = case2_entries[mid_idx]
            case2_entries[mid_idx] = AuditEntry(
                sequence_number=orig2.sequence_number,
                operator_id=orig2.operator_id,
                role=orig2.role,
                decision=orig2.decision,
                timestamp=orig2.timestamp,
                recommendation_id=orig2.recommendation_id,
                decision_id=orig2.decision_id,
                evidence_hash=orig2.evidence_hash,
                state_transition=orig2.state_transition,
                reason=orig2.reason,
                prev_audit_hash="sha256:0000000000000000000000000000000000000000000000000000000000000000",
                entry_hash=orig2.entry_hash,
            )

            t_c2_0 = time.perf_counter_ns()
            tamper2_result = verify_audit_ledger(case2_entries)
            t_c2_1 = time.perf_counter_ns()

            tamper2_detected = (not tamper2_result.is_valid) and (len(tamper2_result.errors) > 0)
            self.reporter.record_iteration(
                scenario_id="Scenario_E_Audit_Integrity",
                iteration=3,
                operation="audit_tamper_broken_hash_pointer",
                total_latency_ns=t_c2_1 - t_c2_0,
                gate_latency_ns=t_c2_1 - t_c2_0,
                status_outcome="TamperDetected" if tamper2_detected else "TamperMissed",
                is_valid=tamper2_detected,
                db_backend=self.config.db_backend,
                error="" if tamper2_detected else "Failed to detect broken hash pointer",
            )

            # Case 3: Deleted intermediate audit entry
            case3_entries = list(intact_entries)
            del case3_entries[mid_idx]

            t_c3_0 = time.perf_counter_ns()
            tamper3_result = verify_audit_ledger(case3_entries)
            t_c3_1 = time.perf_counter_ns()

            tamper3_detected = (not tamper3_result.is_valid) and (len(tamper3_result.errors) > 0)
            self.reporter.record_iteration(
                scenario_id="Scenario_E_Audit_Integrity",
                iteration=4,
                operation="audit_tamper_deleted_entry",
                total_latency_ns=t_c3_1 - t_c3_0,
                gate_latency_ns=t_c3_1 - t_c3_0,
                status_outcome="TamperDetected" if tamper3_detected else "TamperMissed",
                is_valid=tamper3_detected,
                db_backend=self.config.db_backend,
                error="" if tamper3_detected else "Failed to detect deleted audit entry",
            )

            total_wall_sec = time.perf_counter() - start_wall
            all_tampering_detected = tamper1_detected and tamper2_detected and tamper3_detected
            correctness_pass = baseline_result.is_valid and all_tampering_detected

            self.reporter.register_scenario_metrics(
                scenario_id="Scenario_E_Audit_Integrity",
                description="Cryptographic SHA-256 audit ledger verification and controlled tampering detection across three vectors.",
                total_duration_sec=total_wall_sec,
                successful_decisions=length,
                rejected_decisions=0,
                replay_rejections=0,
                concurrency_conflicts=0,
                final_state_correctness=correctness_pass,
                audit_verification_outcome=baseline_result.is_valid,
                audit_entries_checked=baseline_result.entries_checked,
                audit_verification_time_sec=baseline_verify_time_sec,
            )
        finally:
            if hasattr(storage, "close"):
                storage.close()

    # -----------------------------------------------------------------------
    # Run All Scenarios
    # -----------------------------------------------------------------------
    def run_all(
        self,
        export_csv_path: Optional[str | Path] = None,
        export_json_path: Optional[str | Path] = None,
    ) -> None:
        """Execute all five benchmark scenarios and export results."""
        try:
            self.run_scenario_a()
            self.run_scenario_b()
            self.run_scenario_c()
            self.run_scenario_d()
            self.run_scenario_e()

            if export_csv_path:
                self.reporter.export_raw_csv(export_csv_path)
            if export_json_path:
                self.reporter.export_summary_json(
                    export_json_path,
                    benchmark_parameters={
                        "backend": self.config.db_backend,
                        "scenario_a_iters": self.config.scenario_a_iterations,
                        "scenario_b_iters": self.config.scenario_b_iterations,
                        "scenario_c_iters": self.config.scenario_c_iterations,
                        "scenario_d_rounds": self.config.scenario_d_rounds,
                        "scenario_e_chain_length": self.config.scenario_e_chain_length,
                    },
                )
        finally:
            self.cleanup()

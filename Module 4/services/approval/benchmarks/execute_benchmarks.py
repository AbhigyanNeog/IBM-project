"""Executable driver for Module 4 full performance benchmark suite (Phase 7 Step 5).

Executes:
- Pre-execution precondition checks and environment recording.
- Scenario A: Normal workflow (500 iterations).
- Scenario B: Expired evidence rejection (500 iterations).
- Scenario C: Duplicate and replay protection across restart (500 iterations + restart).
- Scenario D: Concurrent competing decisions (50 rounds each for 2, 4, 8, 16 workers).
- Scenario E: Audit verification throughput and 3-way tampering detection
  across 100, 500, 1,000, 2,500, and 5,000 entries.
- Exports benchmark_raw.csv and benchmark_summary.json.
- Verifies correctness invariants and cleanup of temporary databases.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List

from services.approval.benchmarks.fixtures import BenchmarkFixtureGenerator
from services.approval.benchmarks.reporters import (
    BenchmarkIterationRecord,
    BenchmarkReporter,
    ScenarioMetrics,
)
from services.approval.benchmarks.runner import (
    BenchmarkRunner,
    BenchmarkScenarioConfig,
)


def run_pre_execution_checks() -> dict[str, Any]:
    """Perform strict pre-execution precondition verifications."""
    print("=" * 70)
    print("PHASE 7 STEP 5: PRE-EXECUTION PRECONDITION CHECKS")
    print("=" * 70)

    # 1. Environment metadata
    env_info = {
        "operating_system": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "python_version": sys.version.split()[0],
        "python_implementation": platform.python_implementation(),
        "sqlite_version": sqlite3.sqlite_version,
        "architecture": platform.machine(),
        "processor": platform.processor() or "unknown",
    }
    print(f"OS: {env_info['operating_system']} {env_info['os_release']} ({env_info['os_version']})")
    print(f"Python: {env_info['python_version']} ({env_info['python_implementation']})")
    print(f"SQLite: {env_info['sqlite_version']}")
    print(f"CPU: {env_info['processor']} [{env_info['architecture']}]")

    # 2. Verify temporary database isolation
    test_runner = BenchmarkRunner()
    temp_db = test_runner._create_temp_db()
    assert temp_db.parent.exists(), f"Temp directory {temp_db.parent} does not exist"
    assert "module4_bench_" in str(temp_db.parent), "Temporary dir naming isolation failed"
    test_runner.cleanup()
    assert not temp_db.parent.exists(), "Cleanup failed to remove temporary directory"
    print("Precondition PASS: Temporary database isolation verified.")

    # 3. Output directory verification
    output_dir = Path("services/approval/benchmarks/reports")
    output_dir.mkdir(parents=True, exist_ok=True)
    assert output_dir.exists() and os.access(output_dir, os.W_OK), "Reports directory is not writable"
    print(f"Precondition PASS: Output directory verified ({output_dir}).")

    return env_info


def execute_full_benchmarks() -> tuple[BenchmarkReporter, dict[str, Any]]:
    """Execute the full approved benchmark workload and collect actual measurements."""
    env_info = run_pre_execution_checks()
    master_reporter = BenchmarkReporter()

    print("\n" + "=" * 70)
    print("EXECUTING APPROVED BENCHMARK WORKLOAD")
    print("=" * 70)

    # -------------------------------------------------------------------------
    # Scenario A: Normal approval and rejection workflow (500 iterations)
    # -------------------------------------------------------------------------
    print("\n[1/5] Running Scenario A: Normal Workflow (500 iterations)...")
    config_a = BenchmarkScenarioConfig(scenario_a_iterations=500, db_backend="sqlite")
    rep_a = BenchmarkReporter()
    runner_a = BenchmarkRunner(config=config_a, reporter=rep_a)
    t0_a = time.perf_counter()
    runner_a.run_scenario_a(iterations=500)
    t1_a = time.perf_counter()
    runner_a.cleanup()

    met_a = rep_a.scenarios["Scenario_A_Normal_Workflow"]
    assert met_a.final_state_correctness, "Scenario A correctness check failed!"
    assert met_a.successful_decisions == 250, f"Expected 250 approvals, got {met_a.successful_decisions}"
    assert met_a.rejected_decisions == 250, f"Expected 250 rejections, got {met_a.rejected_decisions}"

    master_reporter.raw_records.extend(rep_a.raw_records)
    master_reporter.scenarios["Scenario_A_Normal_Workflow"] = met_a
    print(f"  -> Scenario A completed in {t1_a - t0_a:.2f}s | "
          f"Gate Latency Mean: {met_a.gate_latency_stats.mean_ms:.3f}ms, "
          f"p50: {met_a.gate_latency_stats.median_p50_ms:.3f}ms, "
          f"p95: {met_a.gate_latency_stats.p95_ms:.3f}ms, "
          f"p99: {met_a.gate_latency_stats.p99_ms:.3f}ms, "
          f"Throughput: {met_a.gate_latency_stats.throughput_ops_sec:.1f} ops/sec")

    # -------------------------------------------------------------------------
    # Scenario B: Expired evidence handling (500 iterations)
    # -------------------------------------------------------------------------
    print("\n[2/5] Running Scenario B: Expired Evidence (500 iterations)...")
    config_b = BenchmarkScenarioConfig(scenario_b_iterations=500, db_backend="sqlite")
    rep_b = BenchmarkReporter()
    runner_b = BenchmarkRunner(config=config_b, reporter=rep_b)
    t0_b = time.perf_counter()
    runner_b.run_scenario_b(iterations=500)
    t1_b = time.perf_counter()
    runner_b.cleanup()

    met_b = rep_b.scenarios["Scenario_B_Expired_Evidence"]
    assert met_b.final_state_correctness, "Scenario B correctness check failed!"
    assert met_b.successful_decisions == 0, f"Expected 0 approved, got {met_b.successful_decisions}"
    assert met_b.rejected_decisions == 500, f"Expected 500 rejections, got {met_b.rejected_decisions}"

    master_reporter.raw_records.extend(rep_b.raw_records)
    master_reporter.scenarios["Scenario_B_Expired_Evidence"] = met_b
    print(f"  -> Scenario B completed in {t1_b - t0_b:.2f}s | "
          f"Gate Latency Mean: {met_b.gate_latency_stats.mean_ms:.3f}ms, "
          f"p50: {met_b.gate_latency_stats.median_p50_ms:.3f}ms, "
          f"p95: {met_b.gate_latency_stats.p95_ms:.3f}ms, "
          f"p99: {met_b.gate_latency_stats.p99_ms:.3f}ms, "
          f"Throughput: {met_b.gate_latency_stats.throughput_ops_sec:.1f} ops/sec")

    # -------------------------------------------------------------------------
    # Scenario C: Duplicate and replay protection (500 iterations + restart replay)
    # -------------------------------------------------------------------------
    print("\n[3/5] Running Scenario C: Duplicate & Replay Protection (500 iterations)...")
    config_c = BenchmarkScenarioConfig(scenario_c_iterations=500, db_backend="sqlite")
    rep_c = BenchmarkReporter()
    runner_c = BenchmarkRunner(config=config_c, reporter=rep_c)
    t0_c = time.perf_counter()
    runner_c.run_scenario_c(iterations=500)
    t1_c = time.perf_counter()
    runner_c.cleanup()

    met_c = rep_c.scenarios["Scenario_C_Duplicate_Replay"]
    assert met_c.final_state_correctness, "Scenario C correctness check failed!"
    assert met_c.replay_rejections == 501, f"Expected 501 replay rejections, got {met_c.replay_rejections}"

    post_restart_records = [r for r in rep_c.raw_records if r.operation == "replay_detection_post_restart"]
    assert len(post_restart_records) == 1, "Missing post-restart replay record!"
    assert post_restart_records[0].status_outcome == "Rejected", "Post-restart replay was not rejected!"

    master_reporter.raw_records.extend(rep_c.raw_records)
    master_reporter.scenarios["Scenario_C_Duplicate_Replay"] = met_c
    print(f"  -> Scenario C completed in {t1_c - t0_c:.2f}s | "
          f"Gate Latency Mean: {met_c.gate_latency_stats.mean_ms:.3f}ms, "
          f"p50: {met_c.gate_latency_stats.median_p50_ms:.3f}ms, "
          f"p95: {met_c.gate_latency_stats.p95_ms:.3f}ms, "
          f"p99: {met_c.gate_latency_stats.p99_ms:.3f}ms | "
          f"Post-Restart Latency: {post_restart_records[0].gate_latency_ms:.3f}ms")

    # -------------------------------------------------------------------------
    # Scenario D: Concurrent decisions (50 rounds each for 2, 4, 8, 16 workers)
    # -------------------------------------------------------------------------
    print("\n[4/5] Running Scenario D: Concurrent Competing Decisions (50 rounds x [2, 4, 8, 16] workers)...")
    worker_counts = [2, 4, 8, 16]
    for w in worker_counts:
        print(f"  - Worker count: {w} workers (50 rounds = {50 * w} decisions)...")
        config_d = BenchmarkScenarioConfig(scenario_d_rounds=50, scenario_d_workers=w, db_backend="sqlite")
        rep_d = BenchmarkReporter()
        runner_d = BenchmarkRunner(config=config_d, reporter=rep_d)
        t0_d = time.perf_counter()
        runner_d.run_scenario_d(rounds=50, workers=w)
        t1_d = time.perf_counter()
        runner_d.cleanup()

        met_d = rep_d.scenarios["Scenario_D_Concurrent_Decisions"]
        assert met_d.final_state_correctness, f"Scenario D ({w} workers) correctness check failed!"
        assert met_d.successful_decisions == 50, f"Expected 50 winners, got {met_d.successful_decisions}"
        assert met_d.concurrency_conflicts == 50 * (w - 1), f"Expected {50 * (w - 1)} conflicts, got {met_d.concurrency_conflicts}"

        sc_name = f"Scenario_D_Concurrent_{w}_Workers"
        # Tag raw records with specific worker scenario id
        for r in rep_d.raw_records:
            r.scenario_id = sc_name

        updated_metrics = ScenarioMetrics(
            scenario_id=sc_name,
            description=f"Concurrent competing approval decisions ({w} workers) evaluating SQLite transaction isolation and consistency.",
            total_iterations=met_d.total_iterations,
            successful_decisions=met_d.successful_decisions,
            rejected_decisions=met_d.rejected_decisions,
            replay_rejections=met_d.replay_rejections,
            concurrency_conflicts=met_d.concurrency_conflicts,
            final_state_correctness=met_d.final_state_correctness,
            audit_verification_outcome=met_d.audit_verification_outcome,
            audit_entries_checked=met_d.audit_entries_checked,
            total_latency_stats=met_d.total_latency_stats,
            gate_latency_stats=met_d.gate_latency_stats,
            audit_entries_verified_per_sec=met_d.audit_entries_verified_per_sec,
        )

        master_reporter.raw_records.extend(rep_d.raw_records)
        master_reporter.scenarios[sc_name] = updated_metrics
        print(f"    -> {w} workers completed in {t1_d - t0_d:.2f}s | "
              f"Mean: {met_d.gate_latency_stats.mean_ms:.3f}ms, "
              f"p50: {met_d.gate_latency_stats.median_p50_ms:.3f}ms, "
              f"p95: {met_d.gate_latency_stats.p95_ms:.3f}ms, "
              f"p99: {met_d.gate_latency_stats.p99_ms:.3f}ms, "
              f"Throughput: {met_d.gate_latency_stats.throughput_ops_sec:.1f} ops/sec, "
              f"Conflicts: {met_d.concurrency_conflicts}")

    # -------------------------------------------------------------------------
    # Scenario E: Audit integrity & tampering across chain sizes
    # [100, 500, 1000, 2500, 5000]
    # -------------------------------------------------------------------------
    print("\n[5/5] Running Scenario E: Audit Chain Verification & Controlled Tampering...")
    chain_sizes = [100, 500, 1000, 2500, 5000]
    for size in chain_sizes:
        print(f"  - Chain size: {size} entries (Intact verification + 3 tampering vectors)...")
        config_e = BenchmarkScenarioConfig(scenario_e_chain_length=size, db_backend="sqlite")
        rep_e = BenchmarkReporter()
        runner_e = BenchmarkRunner(config=config_e, reporter=rep_e)
        t0_e = time.perf_counter()
        runner_e.run_scenario_e(chain_length=size)
        t1_e = time.perf_counter()
        runner_e.cleanup()

        met_e = rep_e.scenarios["Scenario_E_Audit_Integrity"]
        assert met_e.final_state_correctness, f"Scenario E ({size} entries) correctness check failed!"
        assert met_e.audit_verification_outcome, f"Scenario E ({size} entries) audit outcome failed!"
        assert met_e.audit_entries_checked == size, f"Expected {size} entries checked, got {met_e.audit_entries_checked}"
        assert met_e.audit_entries_verified_per_sec is not None and met_e.audit_entries_verified_per_sec > 0

        sc_name = f"Scenario_E_Audit_Integrity_{size}_Entries"
        for r in rep_e.raw_records:
            r.scenario_id = sc_name

        updated_metrics = ScenarioMetrics(
            scenario_id=sc_name,
            description=f"Cryptographic SHA-256 audit ledger verification ({size} entries) and controlled tampering detection across three vectors.",
            total_iterations=met_e.total_iterations,
            successful_decisions=met_e.successful_decisions,
            rejected_decisions=met_e.rejected_decisions,
            replay_rejections=met_e.replay_rejections,
            concurrency_conflicts=met_e.concurrency_conflicts,
            final_state_correctness=met_e.final_state_correctness,
            audit_verification_outcome=met_e.audit_verification_outcome,
            audit_entries_checked=met_e.audit_entries_checked,
            total_latency_stats=met_e.total_latency_stats,
            gate_latency_stats=met_e.gate_latency_stats,
            audit_entries_verified_per_sec=met_e.audit_entries_verified_per_sec,
        )

        master_reporter.raw_records.extend(rep_e.raw_records)
        master_reporter.scenarios[sc_name] = updated_metrics

        intact_rec = next(r for r in rep_e.raw_records if r.operation == "audit_chain_verification_intact")
        print(f"    -> {size} entries completed in {t1_e - t0_e:.2f}s | "
              f"Intact Verification Time: {intact_rec.gate_latency_ms:.3f}ms, "
              f"Verification Throughput: {met_e.audit_entries_verified_per_sec:,.1f} entries/sec")

    # -------------------------------------------------------------------------
    # Export artifacts
    # -------------------------------------------------------------------------
    print("\n" + "=" * 70)
    print("EXPORTING BENCHMARK ARTIFACTS")
    print("=" * 70)

    # 1. Workspace root artifacts
    csv_root = Path("benchmark_raw.csv")
    json_root = Path("benchmark_summary.json")

    # 2. Benchmark reports directory artifacts
    reports_dir = Path("services/approval/benchmarks/reports")
    csv_report = reports_dir / "benchmark_raw.csv"
    json_report = reports_dir / "benchmark_summary.json"

    bench_params = {
        "workload": {
            "scenario_a_iterations": 500,
            "scenario_b_iterations": 500,
            "scenario_c_iterations": 500,
            "scenario_d_rounds": 50,
            "scenario_d_worker_counts": [2, 4, 8, 16],
            "scenario_e_chain_sizes": [100, 500, 1000, 2500, 5000],
            "total_raw_records": len(master_reporter.raw_records),
            "db_backend": "sqlite",
            "journal_mode": "WAL",
            "synchronous": "FULL",
        }
    }

    master_reporter.export_raw_csv(csv_root)
    master_reporter.export_summary_json(json_root, benchmark_parameters=bench_params)

    # Copy to reports dir
    shutil.copyfile(csv_root, csv_report)
    shutil.copyfile(json_root, json_report)

    print(f"Artifact exported: {csv_root.resolve()} ({csv_root.stat().st_size:,} bytes)")
    print(f"Artifact exported: {json_root.resolve()} ({json_root.stat().st_size:,} bytes)")
    print(f"Artifact preserved: {csv_report.resolve()}")
    print(f"Artifact preserved: {json_report.resolve()}")

    return master_reporter, env_info


if __name__ == "__main__":
    execute_full_benchmarks()

"""Metrics collector and CSV/JSON exporter for Module 4 performance benchmarks.

Records raw iteration measurements and aggregates statistical distributions
(p50, p95, p99, mean, min, max, throughput) while separating end-to-end latency
from decision-gate overhead. Captures comprehensive environment metadata.
"""

from __future__ import annotations

import csv
import json
import platform
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _percentile(values: list[float], p: float) -> float:
    """Calculate percentile value [0..100] using standard linear interpolation."""
    if not values:
        return 0.0
    sorted_v = sorted(values)
    k = (len(sorted_v) - 1) * (p / 100.0)
    f = int(k)
    c = f + 1
    if c < len(sorted_v):
        return round(sorted_v[f] + (k - f) * (sorted_v[c] - sorted_v[f]), 4)
    return round(sorted_v[f], 4)


@dataclass
class BenchmarkIterationRecord:
    """Raw record of a single benchmark iteration."""
    timestamp_iso: str
    scenario_id: str
    iteration: int
    operation: str
    total_latency_ms: float
    gate_latency_ms: float
    status_outcome: str
    is_valid: bool
    db_backend: str
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LatencyDistribution:
    """Aggregated latency statistics in milliseconds and throughput."""
    mean_ms: float
    median_p50_ms: float
    p95_ms: float
    p99_ms: float
    min_ms: float
    max_ms: float
    throughput_ops_sec: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScenarioMetrics:
    """Summary metrics for a benchmark scenario."""
    scenario_id: str
    description: str
    total_iterations: int
    successful_decisions: int
    rejected_decisions: int
    replay_rejections: int
    concurrency_conflicts: int
    final_state_correctness: bool
    audit_verification_outcome: bool
    audit_entries_checked: int
    total_latency_stats: LatencyDistribution
    gate_latency_stats: LatencyDistribution
    audit_entries_verified_per_sec: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "description": self.description,
            "total_iterations": self.total_iterations,
            "successful_decisions": self.successful_decisions,
            "rejected_decisions": self.rejected_decisions,
            "replay_rejections": self.replay_rejections,
            "concurrency_conflicts": self.concurrency_conflicts,
            "final_state_correctness": self.final_state_correctness,
            "audit_verification_outcome": self.audit_verification_outcome,
            "audit_entries_checked": self.audit_entries_checked,
            "total_latency_stats": self.total_latency_stats.to_dict(),
            "gate_latency_stats": self.gate_latency_stats.to_dict(),
            "audit_entries_verified_per_sec": self.audit_entries_verified_per_sec,
        }


class BenchmarkReporter:
    """Collects iteration metrics and exports structured CSV and JSON reports."""

    def __init__(self) -> None:
        self.raw_records: list[BenchmarkIterationRecord] = []
        self.scenarios: dict[str, ScenarioMetrics] = {}
        self.start_time = datetime.now(timezone.utc).isoformat()

    def record_iteration(
        self,
        *,
        scenario_id: str,
        iteration: int,
        operation: str,
        total_latency_ns: int,
        gate_latency_ns: int,
        status_outcome: str,
        is_valid: bool,
        db_backend: str,
        error: str = "",
    ) -> BenchmarkIterationRecord:
        """Add a raw iteration timing record."""
        total_ms = round(total_latency_ns / 1_000_000.0, 4)
        gate_ms = round(gate_latency_ns / 1_000_000.0, 4)
        rec = BenchmarkIterationRecord(
            timestamp_iso=datetime.now(timezone.utc).isoformat(),
            scenario_id=scenario_id,
            iteration=iteration,
            operation=operation,
            total_latency_ms=total_ms,
            gate_latency_ms=gate_ms,
            status_outcome=status_outcome,
            is_valid=is_valid,
            db_backend=db_backend,
            error=error,
        )
        self.raw_records.append(rec)
        return rec

    def compute_distribution(
        self,
        latencies_ms: list[float],
        total_duration_sec: float,
    ) -> LatencyDistribution:
        """Compute mean, p50, p95, p99, min, max, and throughput from latency samples."""
        if not latencies_ms:
            return LatencyDistribution(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

        mean_val = round(sum(latencies_ms) / len(latencies_ms), 4)
        med_val = _percentile(latencies_ms, 50.0)
        p95_val = _percentile(latencies_ms, 95.0)
        p99_val = _percentile(latencies_ms, 99.0)
        min_val = round(min(latencies_ms), 4)
        max_val = round(max(latencies_ms), 4)
        throughput = round(len(latencies_ms) / total_duration_sec, 2) if total_duration_sec > 0 else 0.0

        return LatencyDistribution(
            mean_ms=mean_val,
            median_p50_ms=med_val,
            p95_ms=p95_val,
            p99_ms=p99_val,
            min_ms=min_val,
            max_ms=max_val,
            throughput_ops_sec=throughput,
        )

    def register_scenario_metrics(
        self,
        *,
        scenario_id: str,
        description: str,
        total_duration_sec: float,
        successful_decisions: int,
        rejected_decisions: int,
        replay_rejections: int,
        concurrency_conflicts: int,
        final_state_correctness: bool,
        audit_verification_outcome: bool,
        audit_entries_checked: int,
        audit_verification_time_sec: Optional[float] = None,
    ) -> ScenarioMetrics:
        """Aggregate recorded iterations for a scenario into summary metrics."""
        scenario_records = [r for r in self.raw_records if r.scenario_id == scenario_id]
        total_ms_list = [r.total_latency_ms for r in scenario_records]
        gate_ms_list = [r.gate_latency_ms for r in scenario_records]

        total_dist = self.compute_distribution(total_ms_list, total_duration_sec)
        gate_dist = self.compute_distribution(gate_ms_list, total_duration_sec)

        verified_rate: Optional[float] = None
        if audit_verification_time_sec is not None and audit_verification_time_sec > 0:
            verified_rate = round(audit_entries_checked / audit_verification_time_sec, 2)

        metrics = ScenarioMetrics(
            scenario_id=scenario_id,
            description=description,
            total_iterations=len(scenario_records),
            successful_decisions=successful_decisions,
            rejected_decisions=rejected_decisions,
            replay_rejections=replay_rejections,
            concurrency_conflicts=concurrency_conflicts,
            final_state_correctness=final_state_correctness,
            audit_verification_outcome=audit_verification_outcome,
            audit_entries_checked=audit_entries_checked,
            total_latency_stats=total_dist,
            gate_latency_stats=gate_dist,
            audit_entries_verified_per_sec=verified_rate,
        )
        self.scenarios[scenario_id] = metrics
        return metrics

    @staticmethod
    def get_environment_metadata() -> dict[str, Any]:
        """Capture operating system, Python, SQLite, and CPU architecture metadata."""
        return {
            "operating_system": platform.system(),
            "os_release": platform.release(),
            "os_version": platform.version(),
            "python_version": sys.version.split()[0],
            "python_implementation": platform.python_implementation(),
            "sqlite_version": sqlite3.sqlite_version,
            "architecture": platform.machine(),
            "processor": platform.processor() or "unknown",
        }

    def export_raw_csv(self, filepath: str | Path) -> None:
        """Export all raw iteration records to CSV."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "timestamp_iso",
                "scenario_id",
                "iteration",
                "operation",
                "total_latency_ms",
                "gate_latency_ms",
                "status_outcome",
                "is_valid",
                "db_backend",
                "error",
            ])
            for r in self.raw_records:
                writer.writerow([
                    r.timestamp_iso,
                    r.scenario_id,
                    r.iteration,
                    r.operation,
                    r.total_latency_ms,
                    r.gate_latency_ms,
                    r.status_outcome,
                    r.is_valid,
                    r.db_backend,
                    r.error,
                ])

    def export_summary_json(
        self,
        filepath: str | Path,
        benchmark_parameters: Optional[dict[str, Any]] = None,
    ) -> None:
        """Export aggregated statistics and environment metadata to JSON."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        summary_payload = {
            "benchmark_metadata": {
                "started_at": self.start_time,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "environment": self.get_environment_metadata(),
                "parameters": benchmark_parameters or {},
            },
            "scenarios": {k: v.to_dict() for k, v in self.scenarios.items()},
        }
        with open(path, mode="w", encoding="utf-8") as f:
            json.dump(summary_payload, f, indent=2)

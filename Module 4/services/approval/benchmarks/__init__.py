"""Performance benchmarking suite for Module 4 (Central AI & Human Approval Service).

Provides:
- Synthetic fixture generators (DomainAlert and ApprovalDecision).
- Benchmark runner supporting Scenarios A through E with nanosecond-resolution timing.
- Metrics collectors and CSV/JSON reporting utilities.
"""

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

__all__ = [
    "BenchmarkFixtureGenerator",
    "BenchmarkIterationRecord",
    "BenchmarkReporter",
    "BenchmarkRunner",
    "BenchmarkScenarioConfig",
    "ScenarioMetrics",
]

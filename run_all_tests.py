#!/usr/bin/env python3
"""NEXORA: Unified Test Runner for Modules 1, 2, and 3.

Executes all unit, contract, dataset adapter, and integration test suites
across Module 1, Module 2, and Module 3 with proper isolation and outputs
a unified summary table.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent

TEST_SUITES = [
    {
        "module": "Module 1 (Trusted Ingestion)",
        "workdir": REPO_ROOT / "Module 1",
        "command": [sys.executable, "-m", "pytest", "-v"],
        "description": "Validation, Checksums, Registration, Datasets & Replay",
    },
    {
        "module": "Module 2 (Unit AI & Edge Tracking)",
        "workdir": REPO_ROOT / "Module 2",
        "command": [sys.executable, "-m", "pytest", "tests/", "-v"],
        "description": "YOLOv8n Detector, ByteTrack, Anomaly Rules & Schemas",
    },
    {
        "module": "Module 3 (Domain Fusion & Risk)",
        "workdir": REPO_ROOT / "Module-3",
        "command": [sys.executable, "-m", "pytest", "tests/", "-v"],
        "description": "Evidence Fusion, OSM Geofencing, Lifecycle & E2E Pipeline",
    },
]


def run_suite(suite: dict) -> dict:
    print("\n" + "=" * 75)
    print(f"RUNNING TEST SUITE: {suite['module']}")
    print(f"Working Directory : {suite['workdir']}")
    print(f"Description       : {suite['description']}")
    print("=" * 75)

    start = time.perf_counter()
    proc = subprocess.run(
        suite["command"],
        cwd=str(suite["workdir"]),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    elapsed = time.perf_counter() - start

    print(proc.stdout)
    passed = proc.stdout.count(" PASSED")
    failed = proc.stdout.count(" FAILED")
    skipped = proc.stdout.count(" SKIPPED")

    return {
        "module": suite["module"],
        "exit_code": proc.returncode,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "elapsed_sec": round(elapsed, 2),
    }


def main():
    print("=" * 75)
    print("  NEXORA HIERARCHICAL AI RESEARCH PROTOTYPE")
    print("  CROSS-MODULE TEST HARNESS (MODULES 1, 2, AND 3)")
    print("=" * 75)

    results = []
    total_start = time.perf_counter()
    for suite in TEST_SUITES:
        res = run_suite(suite)
        results.append(res)
    total_elapsed = time.perf_counter() - total_start

    print("\n" + "=" * 75)
    print("SUMMARY OF ALL TEST RESULTS")
    print("=" * 75)
    print(f"{'Module Name':<38} | {'Passed':<7} | {'Failed':<7} | {'Skipped':<7} | {'Time (s)':<8} | {'Status'}")
    print("-" * 75)

    all_passed = True
    total_passed = 0
    total_failed = 0
    total_skipped = 0

    for r in results:
        status_str = "SUCCESS" if r["exit_code"] == 0 else "FAILURE"
        if r["exit_code"] != 0:
            all_passed = False
        total_passed += r["passed"]
        total_failed += r["failed"]
        total_skipped += r["skipped"]
        print(f"{r['module']:<38} | {r['passed']:<7} | {r['failed']:<7} | {r['skipped']:<7} | {r['elapsed_sec']:<8.2f} | {status_str}")

    print("-" * 75)
    print(f"{'TOTALS':<38} | {total_passed:<7} | {total_failed:<7} | {total_skipped:<7} | {total_elapsed:<8.2f} | {'100% GREEN' if all_passed else 'FAILED'}")
    print("=" * 75)

    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    main()


"""
Stage 2 Runtime and Performance Audit Benchmark for Module 3 Shadow Mode.

Measures:
  1. Baseline processing latency (shadow mode disabled)
  2. Shadow-enabled processing latency (full pipeline with ONNX inference, gating, fusion, observability)
  3. Standalone raw inference latency (TemporalAnomalyDetector ONNX model alone)
  4. Observability overhead (telemetry structuring and metrics updates)
  5. Behavior and latency when the model is unavailable
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.service import DomainFusionService
from src.models import CommonEnvelope
from src.shadow_observability import StructuredShadowRecord, ShadowMetricsCollector, extract_contributing_signals


def make_benchmark_envelope(idx: int) -> CommonEnvelope:
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    speed = 1.2 + (idx % 5) * 0.2
    accel = 0.5 + (idx % 3) * 0.3

    payload = {
        "event_id": f"bench-evt-{idx:04d}",
        "parent_frame_id": f"frame-{idx:04d}",
        "model_id": "yolov8-edge",
        "model_hash": "sha256:" + "c" * 64,
        "class": "person",
        "track_id": f"track-bench-{(idx % 10):02d}",
        "source_id": "cam-bench-01",
        "confidence": 0.92,
        "region": {"x": 0.45, "y": 0.40, "width": 0.10, "height": 0.20},
        "observed_at": now_iso,
        "attributes": {
            "kinematics": {
                "track_id": f"track-bench-{(idx % 10):02d}",
                "source_id": "cam-bench-01",
                "timestamp": now_iso,
                "center": {"x": 0.50, "y": 0.50},
                "bbox": {"x": 0.45, "y": 0.40, "width": 0.10, "height": 0.20},
                "velocity": {"x": speed * 0.7, "y": speed * 0.7, "magnitude": speed},
                "acceleration": {"x": accel * 0.7, "y": accel * 0.7, "magnitude": accel},
                "direction": {"degrees": 45.0},
                "dwell_seconds": 5.0 + idx * 0.1,
                "is_stationary": False,
                "trajectory": [
                    {"center_x": 0.40, "center_y": 0.40, "vx": 0.5, "vy": 0.5, "speed": 0.7},
                    {"center_x": 0.45, "center_y": 0.45, "vx": 0.8, "vy": 0.8, "speed": 1.1},
                    {"center_x": 0.50, "center_y": 0.50, "vx": 1.0, "vy": 1.0, "speed": speed},
                ],
            }
        },
    }

    return CommonEnvelope(
        message_id=f"msg-bench-{idx:04d}",
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="run-bench-audit",
        producer="Module 2",
        produced_at=now_iso,
        correlation_id=f"corr-bench-{idx:04d}",
        causation_id=f"cause-bench-{idx:04d}",
        payload=payload,
    )


def compute_stats(samples_ms: list[float]) -> dict:
    sorted_s = sorted(samples_ms)
    n = len(sorted_s)
    p50_idx = n // 2
    p95_idx = min(int(n * 0.95), n - 1)
    return {
        "mean_ms": round(statistics.mean(sorted_s), 3),
        "std_ms": round(statistics.stdev(sorted_s), 3) if n > 1 else 0.0,
        "p50_ms": round(sorted_s[p50_idx], 3),
        "p95_ms": round(sorted_s[p95_idx], 3),
        "min_ms": round(sorted_s[0], 3),
        "max_ms": round(sorted_s[-1], 3),
        "iterations": n,
    }


def run_benchmarks(num_iterations: int = 100):
    print(f"=== Module 3 Stage 2 Performance Audit ({num_iterations} iterations per phase) ===\n")

    # Warmup
    service_warm = DomainFusionService()
    service_warm.enable_shadow_mode = True
    for i in range(5):
        service_warm.process_unit_event(make_benchmark_envelope(i))

    # Phase 1: Baseline Processing Latency (Shadow Mode DISABLED)
    s_baseline = DomainFusionService()
    s_baseline.enable_shadow_mode = False
    baseline_latencies = []
    for i in range(num_iterations):
        env = make_benchmark_envelope(i)
        t0 = time.perf_counter()
        s_baseline.process_unit_event(env)
        dt = (time.perf_counter() - t0) * 1000.0
        baseline_latencies.append(dt)
    baseline_stats = compute_stats(baseline_latencies)
    print(f"1. Baseline Processing Latency (Shadow Disabled):")
    print(f"   Mean: {baseline_stats['mean_ms']} ms | P50: {baseline_stats['p50_ms']} ms | P95: {baseline_stats['p95_ms']} ms | Max: {baseline_stats['max_ms']} ms\n")

    # Phase 2: Shadow-Enabled Processing Latency (FULL Pipeline)
    s_shadow = DomainFusionService()
    s_shadow.enable_shadow_mode = True
    shadow_latencies = []
    for i in range(num_iterations):
        env = make_benchmark_envelope(i)
        t0 = time.perf_counter()
        s_shadow.process_unit_event(env)
        dt = (time.perf_counter() - t0) * 1000.0
        shadow_latencies.append(dt)
    shadow_stats = compute_stats(shadow_latencies)
    print(f"2. Shadow-Enabled Processing Latency (Full Pipeline):")
    print(f"   Mean: {shadow_stats['mean_ms']} ms | P50: {shadow_stats['p50_ms']} ms | P95: {shadow_stats['p95_ms']} ms | Max: {shadow_stats['max_ms']} ms\n")

    # Phase 3: Standalone Model Inference Latency
    raw_inf_latencies = []
    if s_shadow.anomaly_detector is not None:
        test_env_dict = make_benchmark_envelope(0).payload
        for i in range(num_iterations):
            t0 = time.perf_counter()
            res = s_shadow.anomaly_detector.score_kinematic_trajectory(test_env_dict)
            dt = (time.perf_counter() - t0) * 1000.0
            raw_inf_latencies.append(dt)
        raw_inf_stats = compute_stats(raw_inf_latencies)
        print(f"3. Standalone ONNX Kinematic Inference Latency:")
        print(f"   Mean: {raw_inf_stats['mean_ms']} ms | P50: {raw_inf_stats['p50_ms']} ms | P95: {raw_inf_stats['p95_ms']} ms | Backend: {res.model_backend}\n")
    else:
        raw_inf_stats = {"mean_ms": None, "p50_ms": None, "p95_ms": None}
        print("3. Standalone ONNX Kinematic Inference: DETECTOR UNAVAILABLE\n")

    # Phase 4: Observability Overhead
    # Measure time strictly spent in telemetry structuring, metrics recording, and signal extraction
    collector = ShadowMetricsCollector()
    obs_latencies = []
    sample_env = make_benchmark_envelope(0)
    kin_data = sample_env.payload["attributes"]["kinematics"]
    for i in range(num_iterations):
        t0 = time.perf_counter()
        signals = extract_contributing_signals(kin_data)
        collector.record_event_processed()
        collector.record_latency(inference_ms=0.15, total_ms=0.35)
        rec = StructuredShadowRecord(
            event_id=f"evt-{i}",
            source_id="cam-01",
            track_id="track-01",
            timestamp_iso="2026-11-06T00:00:00Z",
            epoch_timestamp=1762387200.0,
            anomaly_score=0.45,
            fused_ranking_score=0.42,
            contributing_signals=signals,
        )
        _ = rec.to_dict()
        dt = (time.perf_counter() - t0) * 1000.0
        obs_latencies.append(dt)
    obs_stats = compute_stats(obs_latencies)
    print(f"4. Observability Overhead (Structuring + Metrics Recording):")
    print(f"   Mean: {obs_stats['mean_ms']} ms | P50: {obs_stats['p50_ms']} ms | P95: {obs_stats['p95_ms']} ms\n")

    # Phase 5: Model Unavailable Behavior & Latency
    s_unavailable = DomainFusionService()
    s_unavailable.enable_shadow_mode = True
    s_unavailable.anomaly_detector = None  # Force unavailable
    unavail_latencies = []
    for i in range(num_iterations):
        env = make_benchmark_envelope(i)
        t0 = time.perf_counter()
        alert = s_unavailable.process_unit_event(env)
        dt = (time.perf_counter() - t0) * 1000.0
        unavail_latencies.append(dt)
        assert alert is not None
        assert alert.shadow_evidence is not None
        assert alert.shadow_evidence["is_available"] is False
    unavail_stats = compute_stats(unavail_latencies)
    print(f"5. Model Unavailable Fallback Latency:")
    print(f"   Mean: {unavail_stats['mean_ms']} ms | P50: {unavail_stats['p50_ms']} ms | P95: {unavail_stats['p95_ms']} ms | Fallback: SAFE NON-BLOCKING\n")

    # Summary
    delta_mean = shadow_stats['mean_ms'] - baseline_stats['mean_ms']
    print(f"=== Summary Comparison ===")
    print(f"Baseline Mean:            {baseline_stats['mean_ms']} ms")
    print(f"Shadow-Enabled Mean:      {shadow_stats['mean_ms']} ms (Delta: +{delta_mean:.3f} ms)")
    print(f"Raw ONNX Inference Mean:  {raw_inf_stats['mean_ms']} ms")
    print(f"Observability Mean:       {obs_stats['mean_ms']} ms")
    print(f"Model Unavailable Mean:   {unavail_stats['mean_ms']} ms")

    results = {
        "benchmark_date": datetime.now(timezone.utc).isoformat(),
        "iterations": num_iterations,
        "baseline": baseline_stats,
        "shadow_enabled": shadow_stats,
        "raw_inference": raw_inf_stats,
        "observability_overhead": obs_stats,
        "model_unavailable": unavail_stats,
        "delta_mean_ms": round(delta_mean, 3),
    }

    out_file = Path(__file__).resolve().parent / "benchmark_stage2_observability.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved benchmark results to {out_file}")
    return results


if __name__ == "__main__":
    run_benchmarks(100)

import json
import os
import sys
import time
from datetime import datetime, timezone
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.models import (
    CommonEnvelope,
    UnitEventPayload,
    SourceHealthPayload,
    HealthState,
    RiskLevel
)
from src.entity_matcher import EntityMatcher, parse_iso_utc
from src.fusion_engine import FusionEngine
from src.risk_scorer import RiskScorer
from src.explainability import ExplainabilityGenerator


def generate_synthetic_benchmark_dataset(num_samples: int = 120):
    """
    Generates synthetic multi-camera dataset mimicking MOT17/VisDrone object tracks:
    - 60 True Threats: Multi-camera confirmed unattended luggage/boxes in restricted zones
    - 30 Contradictions / Spurious Detections: One camera false-positive, second camera confirms empty ground
    - 30 Benign Objects: Normal chairs/bottles in common zones
    """
    dataset = []
    zones = ["RESTRICTED_ZONE_ALPHA", "PERIMETER_ENTRY_BETA", "CENTRAL_LAB_ZONE", "TABLETOP_TESTBED_1"]
    classes = ["backpack", "box", "bottle", "chair"]

    for i in range(num_samples):
        base_time = f"2026-09-25T12:00:{i%60:02d}.000Z"
        events = []

        if i % 4 in [0, 1]:  # 50% True Threats
            scenario_type = "true_threat_multi_camera"
            is_true_threat = True
            cls = "backpack" if i % 2 == 0 else "box"
            zone = "RESTRICTED_ZONE_ALPHA"

            ev1 = UnitEventPayload(
                event_id=f"ev-1-{i}",
                source_id="cam-01",
                parent_frame_id=f"frame-1-{i}",
                model_id="yolov8-edge",
                model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                class_name=cls,
                track_id=f"track-1-{i}",
                confidence=0.88,
                region={
                    "x": 120.0, "y": 140.0, "width": 64.0, "height": 72.0,
                    "zone": zone,
                    "spatial_coordinates": {"x": 2.4, "y": 3.1, "z": 0.0}
                },
                observed_at=base_time,
                attributes={"unattended": True}
            )
            ev2 = UnitEventPayload(
                event_id=f"ev-2-{i}",
                source_id="cam-02",
                parent_frame_id=f"frame-2-{i}",
                model_id="yolov8-edge",
                model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                class_name=cls,
                track_id=f"track-2-{i}",
                confidence=0.84,
                region={
                    "x": 210.0, "y": 95.0, "width": 60.0, "height": 68.0,
                    "zone": zone,
                    "spatial_coordinates": {"x": 2.5, "y": 3.0, "z": 0.0}
                },
                observed_at=base_time,
                attributes={"unattended": True}
            )
            events.extend([ev1, ev2])

        elif i % 4 == 2:  # 25% Contradiction / Spurious Glare (False Alarm)
            scenario_type = "contradiction_glare"
            is_true_threat = False
            cls = "backpack"
            zone = "CENTRAL_LAB_ZONE"

            ev1 = UnitEventPayload(
                event_id=f"ev-1-{i}",
                source_id="cam-01",
                parent_frame_id=f"frame-1-{i}",
                model_id="yolov8-edge",
                model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                class_name=cls,
                track_id=f"track-1-{i}",
                confidence=0.62,
                region={
                    "x": 100.0, "y": 100.0, "width": 50.0, "height": 50.0,
                    "zone": zone,
                    "spatial_coordinates": {"x": 1.0, "y": 1.0, "z": 0.0}
                },
                observed_at=base_time,
                attributes={"unattended": True}
            )
            ev2 = UnitEventPayload(
                event_id=f"ev-2-{i}",
                source_id="cam-02",
                parent_frame_id=f"frame-2-{i}",
                model_id="yolov8-edge",
                model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                class_name="clear",
                track_id="track-none",
                confidence=0.85,
                region={
                    "x": 105.0, "y": 98.0, "width": 55.0, "height": 55.0,
                    "zone": zone,
                    "spatial_coordinates": {"x": 1.1, "y": 0.9, "z": 0.0}
                },
                observed_at=base_time,
                attributes={}
            )
            events.extend([ev1, ev2])

        else:  # 25% Benign Object in Normal Area
            scenario_type = "benign_object"
            is_true_threat = False
            cls = "chair" if i % 2 == 0 else "bottle"
            zone = "COMMON_CORRIDOR"

            ev1 = UnitEventPayload(
                event_id=f"ev-1-{i}",
                source_id="cam-01",
                parent_frame_id=f"frame-1-{i}",
                model_id="yolov8-edge",
                model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                class_name=cls,
                track_id=f"track-1-{i}",
                confidence=0.91,
                region={
                    "x": 50.0, "y": 50.0, "width": 40.0, "height": 40.0,
                    "zone": zone,
                    "spatial_coordinates": {"x": 0.5, "y": 0.5, "z": 0.0}
                },
                observed_at=base_time,
                attributes={}
            )
            events.append(ev1)

        dataset.append({
            "sample_id": i,
            "scenario_type": scenario_type,
            "is_true_threat": is_true_threat,
            "events": events
        })

    return dataset


def run_benchmark():
    print("=" * 70)
    print("  HEV MODULE 3: ABLATION & BENCHMARK EVALUATION SUITE")
    print("  Comparing Baseline Rule vs. Provenance-Weighted Fusion")
    print("=" * 70)

    dataset = generate_synthetic_benchmark_dataset(120)

    health_reg = {
        "cam-01": SourceHealthPayload(
            event_id="h1", source_id="cam-01", state=HealthState.HEALTHY,
            last_seen="2026-09-25T12:00:00Z", frame_rate=15.0, drop_count=0, reason="OK"
        ),
        "cam-02": SourceHealthPayload(
            event_id="h2", source_id="cam-02", state=HealthState.HEALTHY,
            last_seen="2026-09-25T12:00:00Z", frame_rate=15.0, drop_count=0, reason="OK"
        )
    }

    # 1. Evaluate Baseline
    baseline_latencies = []
    baseline_tp, baseline_fp, baseline_tn, baseline_fn = 0, 0, 0, 0
    baseline_brier_scores = []

    for item in dataset:
        matcher = EntityMatcher()
        engine = FusionEngine(health_reg)
        scorer = RiskScorer()

        t0 = time.perf_counter()
        cluster = None
        for ev in item["events"]:
            cluster = matcher.match_and_cluster(ev)

        conf, spatial = engine.fuse_baseline_rule(cluster)
        level, risk = scorer.calculate_risk(cluster, parse_iso_utc(item["events"][0].observed_at))
        t1 = time.perf_counter()
        baseline_latencies.append((t1 - t0) * 1000.0)

        predicted_threat = (conf >= 0.55 and risk >= 0.60)
        actual_threat = item["is_true_threat"]

        if predicted_threat and actual_threat:
            baseline_tp += 1
        elif predicted_threat and not actual_threat:
            baseline_fp += 1
        elif not predicted_threat and not actual_threat:
            baseline_tn += 1
        else:
            baseline_fn += 1

        target_y = 1.0 if actual_threat else 0.0
        baseline_brier_scores.append((conf - target_y) ** 2)

    # 2. Evaluate Proposed Method
    prop_latencies = []
    prop_tp, prop_fp, prop_tn, prop_fn = 0, 0, 0, 0
    prop_brier_scores = []

    for item in dataset:
        matcher = EntityMatcher()
        engine = FusionEngine(health_reg)
        scorer = RiskScorer()

        t0 = time.perf_counter()
        cluster = None
        for ev in item["events"]:
            cluster = matcher.match_and_cluster(ev)

        ref_time = parse_iso_utc(item["events"][-1].observed_at)
        conf, spatial, sources = engine.fuse_provenance_weighted(cluster, ref_time)
        level, risk = scorer.calculate_risk(cluster, ref_time)
        t1 = time.perf_counter()
        prop_latencies.append((t1 - t0) * 1000.0)

        predicted_threat = (conf >= 0.55 and risk >= 0.60)
        actual_threat = item["is_true_threat"]

        if predicted_threat and actual_threat:
            prop_tp += 1
        elif predicted_threat and not actual_threat:
            prop_fp += 1
        elif not predicted_threat and not actual_threat:
            prop_tn += 1
        else:
            prop_fn += 1

        target_y = 1.0 if actual_threat else 0.0
        prop_brier_scores.append((conf - target_y) ** 2)

    # Metrics computation
    b_prec = baseline_tp / (baseline_tp + baseline_fp) if (baseline_tp + baseline_fp) > 0 else 0
    b_rec = baseline_tp / (baseline_tp + baseline_fn) if (baseline_tp + baseline_fn) > 0 else 0
    b_f1 = 2 * (b_prec * b_rec) / (b_prec + b_rec) if (b_prec + b_rec) > 0 else 0
    b_far = baseline_fp / (baseline_fp + baseline_tn) if (baseline_fp + baseline_tn) > 0 else 0

    p_prec = prop_tp / (prop_tp + prop_fp) if (prop_tp + prop_fp) > 0 else 0
    p_rec = prop_tp / (prop_tp + prop_fn) if (prop_tp + prop_fn) > 0 else 0
    p_f1 = 2 * (p_prec * p_rec) / (p_prec + p_rec) if (p_prec + p_rec) > 0 else 0
    p_far = prop_fp / (prop_fp + prop_tn) if (prop_fp + prop_tn) > 0 else 0

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "total_samples": len(dataset),
        "baseline_rule": {
            "precision": round(b_prec, 4),
            "recall": round(b_rec, 4),
            "f1_score": round(b_f1, 4),
            "false_alert_rate": round(b_far, 4),
            "brier_score_calibration": round(float(np.mean(baseline_brier_scores)), 4),
            "p50_latency_ms": round(float(np.percentile(baseline_latencies, 50)), 2),
            "p95_latency_ms": round(float(np.percentile(baseline_latencies, 95)), 2)
        },
        "proposed_provenance_weighted": {
            "precision": round(p_prec, 4),
            "recall": round(p_rec, 4),
            "f1_score": round(p_f1, 4),
            "false_alert_rate": round(p_far, 4),
            "brier_score_calibration": round(float(np.mean(prop_brier_scores)), 4),
            "p50_latency_ms": round(float(np.percentile(prop_latencies, 50)), 2),
            "p95_latency_ms": round(float(np.percentile(prop_latencies, 95)), 2)
        }
    }

    print("\n[BENCHMARK RESULTS]")
    print(f"Total Test Samples: {len(dataset)}")
    print("-" * 70)
    print(f"{'Metric':<28} | {'Baseline Rule':<18} | {'Proposed Fusion':<18}")
    print("-" * 70)
    print(f"{'Precision':<28} | {results['baseline_rule']['precision']:<18.4f} | {results['proposed_provenance_weighted']['precision']:<18.4f}")
    print(f"{'Recall':<28} | {results['baseline_rule']['recall']:<18.4f} | {results['proposed_provenance_weighted']['recall']:<18.4f}")
    print(f"{'F1 Score':<28} | {results['baseline_rule']['f1_score']:<18.4f} | {results['proposed_provenance_weighted']['f1_score']:<18.4f}")
    print(f"{'False Alert Rate (FAR)':<28} | {results['baseline_rule']['false_alert_rate']:<18.4f} | {results['proposed_provenance_weighted']['false_alert_rate']:<18.4f}")
    print(f"{'Brier Calibration Score':<28} | {results['baseline_rule']['brier_score_calibration']:<18.4f} | {results['proposed_provenance_weighted']['brier_score_calibration']:<18.4f}")
    print(f"{'p50 Latency (ms)':<28} | {results['baseline_rule']['p50_latency_ms']:<18.2f} | {results['proposed_provenance_weighted']['p50_latency_ms']:<18.2f}")
    print(f"{'p95 Latency (ms)':<28} | {results['baseline_rule']['p95_latency_ms']:<18.2f} | {results['proposed_provenance_weighted']['p95_latency_ms']:<18.2f}")
    print("=" * 70)

    out_dir = os.path.dirname(__file__)
    out_path = os.path.join(out_dir, "benchmark_results.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Results successfully saved to: {out_path}\n")
    return results


if __name__ == "__main__":
    run_benchmark()

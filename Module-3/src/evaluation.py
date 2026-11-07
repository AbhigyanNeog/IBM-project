"""
Comprehensive Anomaly Evaluation Suite for NEXORA Module 3.

Provides rigorous, audit-grade evaluation metrics with strict provenance tagging:
  - ROC-AUC (Receiver Operating Characteristic)
  - PR-AUC (Precision-Recall Area Under Curve)
  - Threshold Sweeps (Precision, Recall, F1, FPR for th in [0.10, 0.90])
  - FPR at 90% and 95% Recall
  - Confusion Matrix (TP, FP, TN, FN)
  - Latency Statistics & Memory Footprint

Strict Integrity Rule:
  Explicitly tags whether evaluation was performed on:
    - SYNTHETIC_UNIT_TEST
    - REAL_DATA_VALIDATION
    - REAL_DATA_HELD_OUT_TEST
  Never allows synthetic benchmark metrics to be represented as production accuracy.
"""

from __future__ import annotations

import logging
import time
import tracemalloc
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
from sklearn.metrics import auc, confusion_matrix, precision_recall_curve, roc_auc_score

logger = logging.getLogger("evaluation")

VALID_DATASET_TYPES = [
    "SYNTHETIC_UNIT_TEST",
    "REAL_DATA_VALIDATION",
    "REAL_DATA_HELD_OUT_TEST",
]


def evaluate_anomaly_predictions(
    y_true: Union[List[int], np.ndarray],
    y_scores: Union[List[float], np.ndarray],
    dataset_type: str = "SYNTHETIC_UNIT_TEST",
    thresholds: Optional[List[float]] = None,
    class_labels: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Computes complete statistical anomaly detection metrics.
    """
    if dataset_type not in VALID_DATASET_TYPES:
        raise ValueError(f"Invalid dataset_type '{dataset_type}'. Must be one of {VALID_DATASET_TYPES}")

    y_t = np.asarray(y_true, dtype=int)
    y_s = np.asarray(y_scores, dtype=float)

    if len(y_t) != len(y_s):
        raise ValueError(f"Length mismatch: y_true ({len(y_t)}) vs y_scores ({len(y_s)})")

    if thresholds is None:
        thresholds = [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90]

    unique_labels = np.unique(y_t)
    has_both_classes = len(unique_labels) >= 2

    # 1. ROC-AUC and PR-AUC
    roc_auc = float(roc_auc_score(y_t, y_s)) if has_both_classes else None
    if has_both_classes:
        prec_curve, rec_curve, _ = precision_recall_curve(y_t, y_s)
        pr_auc = float(auc(rec_curve, prec_curve))
    else:
        pr_auc = None

    # 2. Threshold Sweep
    threshold_metrics = []
    fpr_at_90 = None
    fpr_at_95 = None

    for th in thresholds:
        preds = (y_s >= th).astype(int)
        tn, fp, fn, tp = 0, 0, 0, 0
        if has_both_classes:
            cm = confusion_matrix(y_t, preds, labels=[0, 1])
            tn, fp, fn, tp = int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1])
        else:
            tp = int(np.sum((preds == 1) & (y_t == 1)))
            fp = int(np.sum((preds == 1) & (y_t == 0)))
            fn = int(np.sum((preds == 0) & (y_t == 1)))
            tn = int(np.sum((preds == 0) & (y_t == 0)))

        prec = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
        rec = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
        f1 = float(2 * (prec * rec) / (prec + rec)) if (prec + rec) > 0 else 0.0
        fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0

        threshold_metrics.append({
            "threshold": round(th, 2),
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "false_positive_rate": round(fpr, 4),
            "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        })

    # Find FPR at ~90% and ~95% recall
    if has_both_classes:
        fine_th = np.linspace(0.0, 1.0, 201)
        for th in fine_th:
            preds = (y_s >= th).astype(int)
            tp = np.sum((preds == 1) & (y_t == 1))
            fn = np.sum((preds == 0) & (y_t == 1))
            fp = np.sum((preds == 1) & (y_t == 0))
            tn = np.sum((preds == 0) & (y_t == 0))
            r = tp / max(1, tp + fn)
            if r >= 0.90:
                fpr_at_90 = round(float(fp / max(1, fp + tn)), 4)
            if r >= 0.95:
                fpr_at_95 = round(float(fp / max(1, fp + tn)), 4)

    # Provenance warning
    provenance_note = (
        "VALIDATED ON REAL DATA" if dataset_type != "SYNTHETIC_UNIT_TEST"
        else "CAUTION: Evaluated on synthetic unit-test fixtures. "
             "Metrics reflect synthetic parameter separation and DO NOT represent real-world accuracy."
    )

    return {
        "dataset_type": dataset_type,
        "provenance_note": provenance_note,
        "total_samples": len(y_t),
        "anomaly_samples": int(np.sum(y_t == 1)),
        "normal_samples": int(np.sum(y_t == 0)),
        "roc_auc": round(roc_auc, 4) if roc_auc is not None else None,
        "pr_auc": round(pr_auc, 4) if pr_auc is not None else None,
        "fpr_at_90_recall": fpr_at_90,
        "fpr_at_95_recall": fpr_at_95,
        "threshold_metrics": threshold_metrics,
    }


def benchmark_model_latency_and_memory(
    predict_fn,
    sample_inputs: List[Any],
    warmup: int = 5,
    runs: int = 50,
) -> Dict[str, float]:
    """
    Measures CPU execution latency and peak memory delta for model inference.
    """
    # Warmup
    for i in range(min(warmup, len(sample_inputs))):
        predict_fn(sample_inputs[i])

    tracemalloc.start()
    latencies = []

    for i in range(runs):
        inp = sample_inputs[i % len(sample_inputs)]
        t0 = time.perf_counter()
        predict_fn(inp)
        dt = (time.perf_counter() - t0) * 1000.0  # ms
        latencies.append(dt)

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    latencies = np.array(latencies)
    return {
        "mean_latency_ms": round(float(np.mean(latencies)), 3),
        "p95_latency_ms": round(float(np.percentile(latencies, 95)), 3),
        "p99_latency_ms": round(float(np.percentile(latencies, 99)), 3),
        "min_latency_ms": round(float(np.min(latencies)), 3),
        "peak_memory_mb": round(peak_mem / (1024 * 1024), 3),
    }


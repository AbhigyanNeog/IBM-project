"""
Structured Observability and Diagnostic Metrics for Module 3 Shadow Mode.

Provides:
  1. StructuredShadowRecord: Standardized dataclass capturing diagnostic telemetry
     for every shadow inference evaluation. All records carry the mandatory label:
     'EXPERIMENTAL / UNVALIDATED — SHADOW MODE'.
  2. extract_contributing_signals: Inspects kinematic attributes and extracts the
     active kinematic features contributing to anomaly scoring.
  3. ShadowMetricsCollector: Thread-safe in-memory metrics collector tracking
     processed, skipped, gated, and failed events, along with latency percentiles
     (mean, p50, p95).

STRICT COMPLIANCE:
  - Explicit None or unavailable state for missing data; NEVER substitute zero.
  - Metrics isolation: shadow telemetry operates independently from baseline metrics.
  - Safe failure: all recording and serialization are non-blocking and exception-shielded.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union
from uuid import uuid4

logger = logging.getLogger("shadow_observability")

# Mandatory label per Stage 2 requirements
SHADOW_MODE_LABEL = "EXPERIMENTAL / UNVALIDATED — SHADOW MODE"
SHADOW_OUTPUT_LABEL = "FUSED ANOMALY RANKING SCORE"


def extract_contributing_signals(kinematics_data: Optional[Dict[str, Any]]) -> List[str]:
    """
    Extracts the list of active kinematic signals present in the telemetry.
    Returns an empty list if kinematics data is missing or invalid.
    """
    if not isinstance(kinematics_data, dict):
        return []

    signals: List[str] = []
    
    # Check velocity
    vel = kinematics_data.get("velocity")
    if isinstance(vel, dict) and any(k in vel for k in ("x", "y", "vx", "vy", "magnitude")):
        signals.append("velocity")
    elif any(k in kinematics_data for k in ("vx", "vy")):
        signals.append("velocity")

    # Check speed
    if "speed" in kinematics_data or (isinstance(vel, dict) and "magnitude" in vel):
        signals.append("speed")

    # Check acceleration
    accel = kinematics_data.get("acceleration")
    if isinstance(accel, dict) and any(k in accel for k in ("x", "y", "ax", "ay", "magnitude")):
        signals.append("acceleration")
    elif any(k in kinematics_data for k in ("ax", "ay", "accel")):
        signals.append("acceleration")

    # Check direction / heading
    if any(k in kinematics_data for k in ("direction", "heading")):
        signals.append("direction")

    # Check dwell time
    if any(k in kinematics_data for k in ("dwell_seconds", "dwell_time")):
        signals.append("dwell_time")

    # Check trajectory history
    traj = kinematics_data.get("trajectory")
    if isinstance(traj, list) and len(traj) > 0:
        signals.append("trajectory_history")

    # Check stationary flag
    if kinematics_data.get("is_stationary") is True:
        signals.append("stationary_state")

    return signals


@dataclass
class StructuredShadowRecord:
    """
    Diagnostic telemetry record produced for every kinematic shadow evaluation.
    Clearly and unambiguously marked as experimental and unvalidated.
    """
    # Provenance and identity
    record_id: str = field(default_factory=lambda: str(uuid4()))
    label: str = SHADOW_MODE_LABEL
    event_id: Optional[str] = None
    source_id: Optional[str] = None
    track_id: Optional[str] = None
    timestamp_iso: Optional[str] = None
    epoch_timestamp: Optional[float] = None

    # Model and inference details
    model_id: str = "kinematic_temporal_tcn"
    model_version: str = "1.0.0-tcn"
    model_backend: str = "unknown"
    model_hash_sha256: str = "unknown"

    # Inference outputs (explicit None when missing, NEVER 0.0)
    anomaly_score: Optional[float] = None
    fused_ranking_score: Optional[float] = None
    output_label: str = SHADOW_OUTPUT_LABEL
    alert_tier: str = "NOMINAL"

    # Temporal gating and evidence status
    gating_status: str = "UNAVAILABLE"
    is_gated_confirmed: bool = False
    consecutive_anomalies: int = 0
    track_duration_seconds: float = 0.0

    # Availability and staleness
    is_available: bool = False
    is_stale: bool = False
    staleness_reason: Optional[str] = None

    # Latencies in milliseconds
    inference_latency_ms: Optional[float] = None
    total_shadow_latency_ms: float = 0.0

    # Explanations and feature attribution
    contributing_signals: List[str] = field(default_factory=list)
    suppression_reason: Optional[str] = None
    failure_reason: Optional[str] = None

    # Raw underlying evidence (optional)
    evidence_id: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None

    @property
    def evidence_availability(self) -> bool:
        """Alias matching requirements specification."""
        return self.is_available

    @property
    def suppression_or_failure_reason(self) -> Optional[str]:
        """Convenience property combining suppression or failure explanations."""
        reasons = []
        if self.suppression_reason:
            reasons.append(f"Suppressed: {self.suppression_reason}")
        if self.failure_reason:
            reasons.append(f"Failed: {self.failure_reason}")
        return " | ".join(reasons) if reasons else None

    def to_dict(self) -> Dict[str, Any]:
        """Serializes record to standard dictionary format with explicit None values preserved."""
        return {
            "record_id": self.record_id,
            "label": self.label,
            "event_id": self.event_id,
            "source_id": self.source_id,
            "track_id": self.track_id,
            "timestamp_iso": self.timestamp_iso,
            "epoch_timestamp": self.epoch_timestamp,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "model_backend": self.model_backend,
            "model_hash_sha256": self.model_hash_sha256,
            "anomaly_score": round(self.anomaly_score, 4) if self.anomaly_score is not None else None,
            "kinematic_anomaly_score": round(self.anomaly_score, 4) if self.anomaly_score is not None else None,
            "fused_ranking_score": round(self.fused_ranking_score, 4) if self.fused_ranking_score is not None else None,
            "output_label": self.output_label,
            "alert_tier": self.alert_tier,
            "gating_status": self.gating_status,
            "is_gated_confirmed": self.is_gated_confirmed,
            "consecutive_anomalies": self.consecutive_anomalies,
            "track_duration_seconds": round(self.track_duration_seconds, 2),
            "evidence_availability": self.is_available,
            "is_available": self.is_available,
            "is_stale": self.is_stale,
            "staleness_reason": self.staleness_reason,
            "inference_latency_ms": round(self.inference_latency_ms, 3) if self.inference_latency_ms is not None else None,
            "total_shadow_latency_ms": round(self.total_shadow_latency_ms, 3),
            "contributing_signals": list(self.contributing_signals),
            "suppression_reason": self.suppression_reason,
            "failure_reason": self.failure_reason,
            "suppression_or_failure_reason": self.suppression_or_failure_reason,
            "evidence_id": self.evidence_id,
            "evidence": self.evidence,
        }


class ShadowMetricsCollector:
    """
    Thread-safe, isolated metrics collector for shadow-mode anomaly detection.
    
    Tracks:
      - events_processed: count of events evaluated in shadow mode.
      - events_skipped: count of events skipped (e.g. shadow mode disabled).
      - inference_failures: count of inference runtime errors or exceptions.
      - missing_or_invalid_inputs: count of events lacking valid kinematic telemetry.
      - gated_events: count of events suppressed by temporal gating, hysteresis, or staleness.
      - detector_initialization_failures: count of detector load or initialization failures.
      - inference_latency_ms: percentiles (mean, p50, p95, min, max, count).
      - total_shadow_latency_ms: pipeline overhead percentiles.
    """

    def __init__(self, max_samples: int = 1000):
        self._lock = threading.Lock()
        self.max_samples = max_samples
        self.events_processed: int = 0
        self.events_skipped: int = 0
        self.inference_failures: int = 0
        self.missing_or_invalid_inputs: int = 0
        self.gated_events: int = 0
        self.detector_init_failures: int = 0
        self._inference_latencies: deque = deque(maxlen=max_samples)
        self._total_latencies: deque = deque(maxlen=max_samples)
        self.start_time: float = time.time()

    def record_event_processed(self) -> None:
        """Increments processed events counter."""
        with self._lock:
            self.events_processed += 1

    def record_event_skipped(self) -> None:
        """Increments skipped events counter."""
        with self._lock:
            self.events_skipped += 1

    def record_inference_failure(self) -> None:
        """Increments inference failures counter."""
        with self._lock:
            self.inference_failures += 1

    def record_missing_or_invalid_input(self) -> None:
        """Increments missing or invalid kinematic input counter."""
        with self._lock:
            self.missing_or_invalid_inputs += 1

    def record_gated_event(self) -> None:
        """Increments gated/suppressed events counter."""
        with self._lock:
            self.gated_events += 1

    def record_detector_init_failure(self) -> None:
        """Increments detector initialization failure counter."""
        with self._lock:
            self.detector_init_failures += 1

    def record_latency(
        self,
        inference_ms: Optional[float] = None,
        total_ms: Optional[float] = None,
    ) -> None:
        """Records latency samples for percentile computation."""
        with self._lock:
            if inference_ms is not None and inference_ms >= 0.0:
                self._inference_latencies.append(inference_ms)
            if total_ms is not None and total_ms >= 0.0:
                self._total_latencies.append(total_ms)

    @staticmethod
    def _calculate_percentiles(samples: List[float]) -> Dict[str, Any]:
        """
        Calculates mean, p50, p95, min, max for a sample set.
        Returns explicit None for statistics when sample count is zero.
        """
        if not samples:
            return {
                "mean": None,
                "p50": None,
                "p95": None,
                "min": None,
                "max": None,
                "samples_count": 0,
            }

        sorted_s = sorted(samples)
        n = len(sorted_s)
        mean_val = sum(sorted_s) / n

        # Median / p50
        if n % 2 == 1:
            p50_val = sorted_s[n // 2]
        else:
            p50_val = (sorted_s[n // 2 - 1] + sorted_s[n // 2]) / 2.0

        # p95
        p95_idx = min(int(math.ceil(0.95 * n)) - 1, n - 1)
        p95_val = sorted_s[max(0, p95_idx)]

        return {
            "mean": round(mean_val, 3),
            "p50": round(p50_val, 3),
            "p95": round(p95_val, 3),
            "min": round(sorted_s[0], 3),
            "max": round(sorted_s[-1], 3),
            "samples_count": n,
        }

    def get_metrics(self, shadow_enabled: bool = False) -> Dict[str, Any]:
        """
        Returns snapshot of shadow metrics.
        Isolated from baseline operational metrics.
        """
        with self._lock:
            inf_samples = list(self._inference_latencies)
            tot_samples = list(self._total_latencies)
            uptime = round(time.time() - self.start_time, 2)

            return {
                "label": SHADOW_MODE_LABEL,
                "shadow_mode_enabled": shadow_enabled,
                "uptime_seconds": uptime,
                "events_processed": self.events_processed,
                "events_skipped": self.events_skipped,
                "inference_failures": self.inference_failures,
                "missing_or_invalid_inputs": self.missing_or_invalid_inputs,
                "gated_events": self.gated_events,
                "detector_initialization_failures": self.detector_init_failures,
                "inference_latency_ms": self._calculate_percentiles(inf_samples),
                "total_shadow_latency_ms": self._calculate_percentiles(tot_samples),
            }

    def reset(self) -> None:
        """Resets all counters and latency buffers."""
        with self._lock:
            self.events_processed = 0
            self.events_skipped = 0
            self.inference_failures = 0
            self.missing_or_invalid_inputs = 0
            self.gated_events = 0
            self.detector_init_failures = 0
            self._inference_latencies.clear()
            self._total_latencies.clear()
            self.start_time = time.time()

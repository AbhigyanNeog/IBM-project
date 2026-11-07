"""
Anomaly Evidence Packaging & Operational Traceability Schema for NEXORA Module 3.

Provides structured, audit-grade evidence records for potential kinematic
and video anomalies detected by the AI pipeline.

Safety Directive:
  Under no circumstances may an anomalous movement observation be labeled
  or described as a 'confirmed crime', 'assault', 'theft', or 'confirmed threat'.
  All records explicitly carry an authoritative disclaimer and contributing signal
  breakdowns to ensure full operator transparency and human-in-the-loop oversight.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union


@dataclass
class AnomalyEvidenceRecord:
    # 1. Identity & Provenance
    evidence_id: str
    source_id: str
    track_id: str
    class_name: str
    timestamp_iso: str
    epoch_timestamp: float

    # 2. Temporal & Tracking Metrics
    track_duration_seconds: float
    consecutive_anomalous_windows: int
    is_gated_confirmed: bool
    gating_status: str

    # 3. Model Inference & Scoring
    raw_anomaly_score: float
    output_label: str  # "ANOMALY_SCORE" (uncalibrated) or "CALIBRATED_PROBABILITY"
    alert_tier: str    # "NOMINAL", "ELEVATED_ATTENTION", "HIGH_ANOMALY"
    model_version: str
    model_backend: str
    model_hash_sha256: str

    # 4. Kinematic Observation Breakdown
    observed_kinematics: Dict[str, Any]
    peak_segment_index: int
    temporal_profile: List[float]

    # 5. Contributing Signals (Human-Interpretable Explanation)
    contributing_signals: List[str]
    explanation: str

    # 6. Photogrammetric Localization (if calibrated)
    localization: Optional[Dict[str, Any]] = None

    # 7. Visual Evidence Frame Reference & Checksum
    evidence_frame_ref: Optional[str] = None
    evidence_frame_sha256: Optional[str] = None

    # 8. Operational Human-in-the-Loop Disclaimer
    disclaimer: str = (
        "AI-detected behavioral movement anomaly. Requires operator verification. "
        "Not a confirmed crime or threat."
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_id": self.source_id,
            "track_id": self.track_id,
            "class_name": self.class_name,
            "timestamp_iso": self.timestamp_iso,
            "epoch_timestamp": round(self.epoch_timestamp, 3),
            "track_duration_seconds": round(self.track_duration_seconds, 3),
            "consecutive_anomalous_windows": self.consecutive_anomalous_windows,
            "is_gated_confirmed": self.is_gated_confirmed,
            "gating_status": self.gating_status,
            "raw_anomaly_score": round(self.raw_anomaly_score, 4),
            "output_label": self.output_label,
            "alert_tier": self.alert_tier,
            "model_version": self.model_version,
            "model_backend": self.model_backend,
            "model_hash_sha256": self.model_hash_sha256,
            "observed_kinematics": self.observed_kinematics,
            "peak_segment_index": self.peak_segment_index,
            "temporal_profile": [round(s, 4) for s in self.temporal_profile],
            "contributing_signals": self.contributing_signals,
            "explanation": self.explanation,
            "localization": self.localization,
            "evidence_frame_ref": self.evidence_frame_ref,
            "evidence_frame_sha256": self.evidence_frame_sha256,
            "disclaimer": self.disclaimer,
        }


def build_evidence_record(
    source_id: str,
    track_id: str,
    class_name: str,
    timestamp_iso: str,
    epoch_timestamp: float,
    track_duration_seconds: float,
    raw_anomaly_score: float,
    temporal_scores: List[float],
    peak_segment_index: int,
    model_version: str,
    model_backend: str,
    model_hash_sha256: str,
    is_gated_confirmed: bool,
    gating_status: str,
    consecutive_windows: int,
    observed_kinematics: Dict[str, Any],
    localization: Optional[Dict[str, Any]] = None,
    frame_ref: Optional[str] = None,
    frame_sha256: Optional[str] = None,
) -> AnomalyEvidenceRecord:
    """
    Constructs an audit-ready AnomalyEvidenceRecord with automatic contributing signal analysis.
    """
    # Analyze contributing signals
    signals = []
    speed = float(observed_kinematics.get("speed", observed_kinematics.get("velocity", 0.0)) or 0.0)
    accel = float(observed_kinematics.get("accel", observed_kinematics.get("acceleration_mag", 0.0)) or 0.0)
    dwell = float(observed_kinematics.get("dwell_seconds", 0.0) or 0.0)

    if speed > 0.5:
        signals.append(f"high_velocity_burst (speed={speed:.2f} norm_units/s)")
    if accel > 1.0:
        signals.append(f"rapid_acceleration_spike (accel={accel:.2f} norm_units/s2)")
    if dwell > 15.0:
        signals.append(f"prolonged_stationary_dwell (dwell={dwell:.1f}s)")
    if raw_anomaly_score > 0.75:
        signals.append(f"high_tcn_temporal_burst (peak_segment={peak_segment_index})")

    if not signals:
        signals.append("atypical_trajectory_sequence")

    # Generate unique evidence ID
    evidence_id = f"EV-ANOM-{source_id}-{track_id}-{int(epoch_timestamp)}"

    # Determine alert tier
    if raw_anomaly_score < 0.40:
        tier = "NOMINAL"
    elif raw_anomaly_score < 0.75:
        tier = "ELEVATED_ATTENTION"
    else:
        tier = "HIGH_ANOMALY"

    return AnomalyEvidenceRecord(
        evidence_id=evidence_id,
        source_id=source_id,
        track_id=track_id,
        class_name=class_name,
        timestamp_iso=timestamp_iso,
        epoch_timestamp=epoch_timestamp,
        track_duration_seconds=track_duration_seconds,
        consecutive_anomalous_windows=consecutive_windows,
        is_gated_confirmed=is_gated_confirmed,
        gating_status=gating_status,
        raw_anomaly_score=raw_anomaly_score,
        output_label="ANOMALY_SCORE",
        alert_tier=tier,
        model_version=model_version,
        model_backend=model_backend,
        model_hash_sha256=model_hash_sha256,
        observed_kinematics=observed_kinematics,
        peak_segment_index=peak_segment_index,
        temporal_profile=temporal_scores,
        contributing_signals=signals,
        explanation=f"Observed behavioral divergence on {class_name} [{track_id}] via {', '.join(signals)}.",
        localization=localization,
        evidence_frame_ref=frame_ref,
        evidence_frame_sha256=frame_sha256,
    )


"""
Unified Anomaly Evidence Fusion Adapter for NEXORA Module 3.

Bridges:
  1. CVPR 2018 UCF-Crime video-level anomaly model (4096-dim global scene features)
  2. Module 2 ByteTrack kinematic trajectory features (localized track bounding boxes)
  3. Module 3 deterministic rule-based risk indicators

Safety and Audit Directives:
  - Output is strictly labeled 'FUSED ANOMALY RANKING SCORE'. Under no circumstances
    may any fused score or behavioral observation be labeled 'crime probability'
    or 'confirmed crime/threat'.
  - Human review in Module 4 is strictly mandatory (human_review_required = True).
  - Multi-Object Spatial Attribution Guardrail: Global scene-level C3D video anomaly
    scores CANNOT be attributed to an individual entity when multiple objects are co-present.
    Such events are classified as CO_OCCURRING_UNLINKED with explicit provenance disclaimers.
  - Zero-Substitution Prevention: Missing or stale signals must NEVER be replaced with 0.0
    or default values; they are explicitly flagged with is_available = False / is_stale = True.
  - Calibration Readiness Guardrail: Probability calibration (e.g. Platt scaling) is blocked
    until at least 100 balanced validation pairs per class are available and verified.
"""

from __future__ import annotations

import hashlib
import logging
import math
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

logger = logging.getLogger("anomaly_fusion")

# System Constants
OUTPUT_LABEL = "FUSED ANOMALY RANKING SCORE"
SYSTEM_DISCLAIMER = (
    "AI-detected multi-modal anomaly ranking score. Not a confirmed crime or threat. "
    "Requires human operator review in Module 4."
)
MAX_TEMPORAL_DRIFT_SECONDS = 5.0
MIN_CALIBRATION_SAMPLES_PER_CLASS = 100

CVPR_MODEL_VERSION = "cvpr2018-ucf-crime-official-v1"
CVPR_MODEL_NAME = "cvpr2018_c3d_mlp"
KINEMATIC_MODEL_VERSION = "v1.0.0-phase3"
KINEMATIC_MODEL_NAME = "kinematic_trajectory_tcn"

# Model SHA-256 Hashes
DEFAULT_CVPR_ONNX_HASH = "sha256:53a1226c56f975b74b75e323898da4a5eb1ffb92ad9ddb53033b79855eb0b01f"
DEFAULT_KINEMATIC_ONNX_HASH = "sha256:12a514ad1473662dcecfb5074c3e8fdbd16c4082124b0f2652a2c1dcb3e8f8af"


class AssociationType(str, Enum):
    """Spatial and evidential association boundary between signals."""
    VIDEO_LEVEL_SCENE = "VIDEO_LEVEL_SCENE"
    TRACK_LEVEL_KINEMATIC = "TRACK_LEVEL_KINEMATIC"
    CO_OCCURRING_UNLINKED = "CO_OCCURRING_UNLINKED"


class FusionMethod(str, Enum):
    """Supported evidence fusion strategies."""
    INDEPENDENT_VECTOR = "INDEPENDENT_VECTOR"
    MAX_EVIDENCE_RANKING = "MAX_EVIDENCE_RANKING"
    RULE_WEIGHTED_HEURISTIC = "RULE_WEIGHTED_HEURISTIC"


class CalibrationStatus(str, Enum):
    """Statistical calibration status."""
    UNCALIBRATED_RANKING_SCORE = "UNCALIBRATED_RANKING_SCORE"
    CALIBRATED_PROBABILITY = "CALIBRATED_PROBABILITY"


class AlertTier(str, Enum):
    """Standardized operational alert tier."""
    NOMINAL = "NOMINAL"
    ELEVATED_ATTENTION = "ELEVATED_ATTENTION"
    HIGH_ANOMALY = "HIGH_ANOMALY"


@dataclass
class SignalProvenance:
    """Audit-grade provenance metadata for an individual sensor or model signal."""
    model_name: str
    model_version: str
    source_id: str
    timestamp_iso: str
    epoch_timestamp: float
    model_hash_sha256: Optional[str] = None
    latency_ms: float = 0.0
    is_available: bool = True
    is_stale: bool = False
    staleness_reason: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "source_id": self.source_id,
            "timestamp_iso": self.timestamp_iso,
            "epoch_timestamp": round(self.epoch_timestamp, 3),
            "model_hash_sha256": self.model_hash_sha256,
            "latency_ms": round(self.latency_ms, 3),
            "is_available": self.is_available,
            "is_stale": self.is_stale,
            "staleness_reason": self.staleness_reason,
            "metadata": self.metadata,
        }


@dataclass
class ExplainabilityTrace:
    """Human-interpretable explanation of fusion weights, inputs, and rationale."""
    fusion_method: str
    raw_signals: Dict[str, Optional[float]]
    weights_applied: Dict[str, float]
    contributing_signals: List[str]
    summary: str
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fusion_method": self.fusion_method,
            "raw_signals": {
                k: (round(v, 4) if v is not None else None)
                for k, v in self.raw_signals.items()
            },
            "weights_applied": {
                k: round(v, 4) for k, v in self.weights_applied.items()
            },
            "contributing_signals": self.contributing_signals,
            "summary": self.summary,
            "warnings": self.warnings,
        }


@dataclass
class UnifiedAnomalyEvidence:
    """
    Standardized, audit-grade unified evidence representation combining video-level,
    kinematic-level, and deterministic signals.
    """
    evidence_id: str
    timestamp_iso: str
    epoch_timestamp: float
    source_id: str
    event_id: Optional[str] = None
    track_id: Optional[str] = None
    association_type: AssociationType = AssociationType.VIDEO_LEVEL_SCENE
    association_reason: str = ""

    # Video anomaly signal
    video_anomaly_score: Optional[float] = None
    video_provenance: Optional[SignalProvenance] = None

    # Kinematic anomaly signal
    kinematic_anomaly_score: Optional[float] = None
    kinematic_provenance: Optional[SignalProvenance] = None

    # Deterministic risk indicators
    deterministic_risk_score: Optional[float] = None
    deterministic_risk_flags: List[str] = field(default_factory=list)

    # Fused output
    fused_ranking_score: Optional[float] = None
    output_label: str = OUTPUT_LABEL
    alert_tier: AlertTier = AlertTier.NOMINAL
    fusion_method: FusionMethod = FusionMethod.RULE_WEIGHTED_HEURISTIC
    explainability: Optional[ExplainabilityTrace] = None

    # Governance & Safety
    calibration_status: CalibrationStatus = CalibrationStatus.UNCALIBRATED_RANKING_SCORE
    human_review_required: bool = True
    disclaimer: str = SYSTEM_DISCLAIMER

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "timestamp_iso": self.timestamp_iso,
            "epoch_timestamp": round(self.epoch_timestamp, 3),
            "source_id": self.source_id,
            "event_id": self.event_id,
            "track_id": self.track_id,
            "association_type": self.association_type.value if isinstance(self.association_type, AssociationType) else str(self.association_type),
            "association_reason": self.association_reason,
            "video_anomaly_score": round(self.video_anomaly_score, 4) if self.video_anomaly_score is not None else None,
            "video_provenance": self.video_provenance.to_dict() if self.video_provenance else None,
            "kinematic_anomaly_score": round(self.kinematic_anomaly_score, 4) if self.kinematic_anomaly_score is not None else None,
            "kinematic_provenance": self.kinematic_provenance.to_dict() if self.kinematic_provenance else None,
            "deterministic_risk_score": round(self.deterministic_risk_score, 4) if self.deterministic_risk_score is not None else None,
            "deterministic_risk_flags": self.deterministic_risk_flags,
            "fused_ranking_score": round(self.fused_ranking_score, 4) if self.fused_ranking_score is not None else None,
            "output_label": self.output_label,
            "alert_tier": self.alert_tier.value if isinstance(self.alert_tier, AlertTier) else str(self.alert_tier),
            "fusion_method": self.fusion_method.value if isinstance(self.fusion_method, FusionMethod) else str(self.fusion_method),
            "explainability": self.explainability.to_dict() if self.explainability else None,
            "calibration_status": self.calibration_status.value if isinstance(self.calibration_status, CalibrationStatus) else str(self.calibration_status),
            "human_review_required": self.human_review_required,
            "disclaimer": self.disclaimer,
        }


def check_calibration_readiness(
    sample_count_pos: int,
    sample_count_neg: int,
    has_multimodal_pairs: bool = True,
    is_source_split: bool = True,
    min_samples_per_class: int = MIN_CALIBRATION_SAMPLES_PER_CLASS,
) -> Tuple[bool, str]:
    """
    Evaluates whether the empirical dataset satisfies statistical requirements
    for calibrating raw ranking scores into continuous probabilities.

    Guards against empirical distortion caused by calibrating on sparse datasets
    (< 100 samples per class) or datasets lacking video-source split separation.
    """
    if not has_multimodal_pairs:
        return (
            False,
            "Missing multi-modal paired validation dataset: C3D video features are not "
            "synchronized with spatial bounding-box kinematic trajectories.",
        )
    if not is_source_split:
        return (
            False,
            "Dataset split is not partitioned by unique video source ID; severe temporal "
            "leakage will corrupt calibration parameters.",
        )
    if sample_count_pos < min_samples_per_class:
        return (
            False,
            f"Insufficient anomalous samples: found {sample_count_pos}, minimum required {min_samples_per_class} per class.",
        )
    if sample_count_neg < min_samples_per_class:
        return (
            False,
            f"Insufficient normal samples: found {sample_count_neg}, minimum required {min_samples_per_class} per class.",
        )
    return (
        True,
        f"Calibration statistical prerequisites satisfied ({sample_count_pos} pos, {sample_count_neg} neg samples).",
    )


def parse_timestamp_safe(ts: Any) -> Tuple[str, float]:
    """
    Normalizes timestamps to (ISO 8601 UTC string, float epoch seconds).
    Handles ISO strings, unix epochs, datetime objects, and None.
    """
    if ts is None:
        now_dt = datetime.now(timezone.utc)
        return now_dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", now_dt.timestamp()

    if isinstance(ts, (int, float)):
        epoch = float(ts)
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", epoch

    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", ts.timestamp()

    if isinstance(ts, str):
        try:
            iso_str = ts
            if iso_str.endswith("Z"):
                clean_str = iso_str[:-1] + "+00:00"
            else:
                clean_str = iso_str
            dt = datetime.fromisoformat(clean_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", dt.timestamp()
        except Exception:
            try:
                epoch = float(ts)
                dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", epoch
            except Exception:
                now_dt = datetime.now(timezone.utc)
                return now_dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", now_dt.timestamp()

    now_dt = datetime.now(timezone.utc)
    return now_dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", now_dt.timestamp()


class AnomalyFusionAdapter:
    """
    Modular, auditable fusion adapter between Module 2 kinematic tracking features,
    CVPR 2018 video anomaly predictions, and Module 3 deterministic risk indicators.
    """

    def __init__(
        self,
        max_temporal_drift_seconds: float = MAX_TEMPORAL_DRIFT_SECONDS,
        base_weights: Optional[Dict[str, float]] = None,
        min_calibration_samples: int = MIN_CALIBRATION_SAMPLES_PER_CLASS,
    ):
        self.max_temporal_drift_seconds = float(max_temporal_drift_seconds)
        self.base_weights = base_weights or {
            "video": 0.35,
            "kinematic": 0.40,
            "deterministic": 0.25,
        }
        self.min_calibration_samples = min_calibration_samples

    def check_calibration_readiness(
        self,
        sample_count_pos: int,
        sample_count_neg: int,
        has_multimodal_pairs: bool = True,
        is_source_split: bool = True,
    ) -> Tuple[bool, str]:
        """Validates whether calibration parameters can be applied safely."""
        return check_calibration_readiness(
            sample_count_pos=sample_count_pos,
            sample_count_neg=sample_count_neg,
            has_multimodal_pairs=has_multimodal_pairs,
            is_source_split=is_source_split,
            min_samples_per_class=self.min_calibration_samples,
        )

    def extract_video_signal(
        self,
        video_input: Any,
        source_id: str,
        reference_epoch: float,
    ) -> Tuple[Optional[float], SignalProvenance]:
        """
        Extracts video anomaly score and provenance from prediction objects or dicts.
        Never substitutes 0.0 for missing or unproduced signals.
        """
        if video_input is None:
            now_iso, now_epoch = parse_timestamp_safe(reference_epoch)
            return None, SignalProvenance(
                model_name=CVPR_MODEL_NAME,
                model_version=CVPR_MODEL_VERSION,
                source_id=source_id,
                timestamp_iso=now_iso,
                epoch_timestamp=now_epoch,
                model_hash_sha256=DEFAULT_CVPR_ONNX_HASH,
                is_available=False,
                staleness_reason="No video anomaly prediction provided.",
            )

        # Handle numeric float
        if isinstance(video_input, (float, int)):
            score = float(np.clip(float(video_input), 0.0, 1.0))
            now_iso, now_epoch = parse_timestamp_safe(reference_epoch)
            return score, SignalProvenance(
                model_name=CVPR_MODEL_NAME,
                model_version=CVPR_MODEL_VERSION,
                source_id=source_id,
                timestamp_iso=now_iso,
                epoch_timestamp=now_epoch,
                model_hash_sha256=DEFAULT_CVPR_ONNX_HASH,
                is_available=True,
            )

        # Handle CVPRAnomalyPrediction or object with attributes
        raw_score = getattr(video_input, "bag_score", None)
        if raw_score is None:
            raw_score = getattr(video_input, "anomaly_score", None)
        if raw_score is None and isinstance(video_input, dict):
            raw_score = video_input.get("bag_score", video_input.get("anomaly_score", video_input.get("score")))

        if raw_score is None:
            now_iso, now_epoch = parse_timestamp_safe(reference_epoch)
            return None, SignalProvenance(
                model_name=CVPR_MODEL_NAME,
                model_version=CVPR_MODEL_VERSION,
                source_id=source_id,
                timestamp_iso=now_iso,
                epoch_timestamp=now_epoch,
                model_hash_sha256=DEFAULT_CVPR_ONNX_HASH,
                is_available=False,
                staleness_reason="Video input missing anomaly score field.",
            )

        score = float(np.clip(float(raw_score), 0.0, 1.0))

        # Extract timestamp
        ts_val = getattr(video_input, "epoch_timestamp", None)
        if ts_val is None:
            ts_val = getattr(video_input, "timestamp", None)
        if ts_val is None and isinstance(video_input, dict):
            ts_val = video_input.get("epoch_timestamp", video_input.get("timestamp", video_input.get("timestamp_iso")))
        ts_iso, ts_epoch = parse_timestamp_safe(ts_val if ts_val is not None else reference_epoch)

        # Check temporal drift
        drift = abs(reference_epoch - ts_epoch)
        is_stale = drift > self.max_temporal_drift_seconds
        staleness_reason = (
            f"Temporal drift {drift:.2f}s exceeds {self.max_temporal_drift_seconds:.1f}s threshold."
            if is_stale
            else None
        )

        latency_ms = float(getattr(video_input, "latency_ms", 0.0) or (video_input.get("latency_ms", 0.0) if isinstance(video_input, dict) else 0.0))
        model_version = str(getattr(video_input, "model_version", CVPR_MODEL_VERSION) or CVPR_MODEL_VERSION)

        prov = SignalProvenance(
            model_name=CVPR_MODEL_NAME,
            model_version=model_version,
            source_id=source_id,
            timestamp_iso=ts_iso,
            epoch_timestamp=ts_epoch,
            model_hash_sha256=DEFAULT_CVPR_ONNX_HASH,
            latency_ms=latency_ms,
            is_available=True,
            is_stale=is_stale,
            staleness_reason=staleness_reason,
            metadata={
                "peak_segment_index": getattr(video_input, "peak_segment_index", None) or (video_input.get("peak_segment_index") if isinstance(video_input, dict) else None),
                "mean_score": getattr(video_input, "mean_score", None) or (video_input.get("mean_score") if isinstance(video_input, dict) else None),
            },
        )
        return score, prov

    def extract_kinematic_signal(
        self,
        kinematic_input: Any,
        source_id: str,
        reference_epoch: float,
    ) -> Tuple[Optional[float], SignalProvenance, Optional[str], Optional[str]]:
        """
        Extracts kinematic anomaly score, provenance, track_id, and event_id.
        Never substitutes 0.0 for missing kinematic observations.
        """
        if kinematic_input is None:
            now_iso, now_epoch = parse_timestamp_safe(reference_epoch)
            return (
                None,
                SignalProvenance(
                    model_name=KINEMATIC_MODEL_NAME,
                    model_version=KINEMATIC_MODEL_VERSION,
                    source_id=source_id,
                    timestamp_iso=now_iso,
                    epoch_timestamp=now_epoch,
                    model_hash_sha256=DEFAULT_KINEMATIC_ONNX_HASH,
                    is_available=False,
                    staleness_reason="No kinematic trajectory data provided.",
                ),
                None,
                None,
            )

        # Handle numeric float
        if isinstance(kinematic_input, (float, int)):
            score = float(np.clip(float(kinematic_input), 0.0, 1.0))
            now_iso, now_epoch = parse_timestamp_safe(reference_epoch)
            return (
                score,
                SignalProvenance(
                    model_name=KINEMATIC_MODEL_NAME,
                    model_version=KINEMATIC_MODEL_VERSION,
                    source_id=source_id,
                    timestamp_iso=now_iso,
                    epoch_timestamp=now_epoch,
                    model_hash_sha256=DEFAULT_KINEMATIC_ONNX_HASH,
                    is_available=True,
                ),
                None,
                None,
            )

        track_id = getattr(kinematic_input, "track_id", None)
        event_id = getattr(kinematic_input, "event_id", None)
        if isinstance(kinematic_input, dict):
            track_id = track_id or kinematic_input.get("track_id")
            event_id = event_id or kinematic_input.get("event_id")

        # Extract timestamp
        ts_val = getattr(kinematic_input, "epoch_timestamp", None)
        if ts_val is None:
            ts_val = getattr(kinematic_input, "observed_at", None)
        if ts_val is None:
            ts_val = getattr(kinematic_input, "timestamp_iso", None)
        if ts_val is None and isinstance(kinematic_input, dict):
            ts_val = kinematic_input.get("epoch_timestamp", kinematic_input.get("observed_at", kinematic_input.get("timestamp_iso")))
        ts_iso, ts_epoch = parse_timestamp_safe(ts_val if ts_val is not None else reference_epoch)

        drift = abs(reference_epoch - ts_epoch)
        is_stale = drift > self.max_temporal_drift_seconds
        staleness_reason = (
            f"Temporal drift {drift:.2f}s exceeds {self.max_temporal_drift_seconds:.1f}s threshold."
            if is_stale
            else None
        )

        # Score extraction: AnomalyEvidenceRecord vs UnitEvent vs dict
        raw_score = getattr(kinematic_input, "raw_anomaly_score", None)
        if raw_score is None:
            raw_score = getattr(kinematic_input, "anomaly_score", None)
        if raw_score is None and isinstance(kinematic_input, dict):
            raw_score = kinematic_input.get("raw_anomaly_score", kinematic_input.get("anomaly_score", kinematic_input.get("score")))

        # Check attributes dict
        attributes = getattr(kinematic_input, "attributes", None)
        if isinstance(kinematic_input, dict) and attributes is None:
            attributes = kinematic_input.get("attributes", {})
        if isinstance(attributes, dict):
            if raw_score is None and "anomaly_score" in attributes:
                raw_score = attributes["anomaly_score"]
            kinematics_meta = attributes.get("kinematics", {})
        else:
            kinematics_meta = {}

        # If still None, check if kinematic observation itself has anomaly indicators
        if raw_score is None and kinematics_meta:
            # Derive ranking heuristic from physical spikes if explicit model score wasn't run
            speed = float(kinematics_meta.get("speed", 0.0) or 0.0)
            accel = float(kinematics_meta.get("accel", 0.0) or 0.0)
            dwell = float(kinematics_meta.get("dwell_time", 0.0) or 0.0)
            # normalized speed > 1.0 or accel > 2.0 indicates elevated behavior
            if speed > 0.8 or accel > 1.5:
                raw_score = min(1.0, 0.40 + 0.3 * (speed / 2.0) + 0.3 * (accel / 5.0))

        score = float(np.clip(float(raw_score), 0.0, 1.0)) if raw_score is not None else None
        is_avail = score is not None

        prov = SignalProvenance(
            model_name=KINEMATIC_MODEL_NAME,
            model_version=KINEMATIC_MODEL_VERSION,
            source_id=source_id,
            timestamp_iso=ts_iso,
            epoch_timestamp=ts_epoch,
            model_hash_sha256=DEFAULT_KINEMATIC_ONNX_HASH,
            is_available=is_avail,
            is_stale=is_stale,
            staleness_reason=staleness_reason if is_stale else (None if is_avail else "No kinematic anomaly score available."),
            metadata={
                "track_id": str(track_id) if track_id is not None else None,
                "has_trajectory_history": bool(kinematics_meta.get("track_history")),
            },
        )
        return score, prov, (str(track_id) if track_id is not None else None), (str(event_id) if event_id is not None else None)

    def extract_deterministic_signal(
        self,
        deterministic_input: Any,
    ) -> Tuple[Optional[float], List[str]]:
        """
        Extracts deterministic risk indicators and calculates a deterministic risk score.
        Preserves individual rule flags for operator explainability.
        """
        if deterministic_input is None:
            return None, []

        # Float score directly
        if isinstance(deterministic_input, (float, int)):
            score = float(np.clip(float(deterministic_input), 0.0, 1.0))
            return score, ["direct_deterministic_score"]

        # List of rule tags
        if isinstance(deterministic_input, list):
            flags = [str(item) for item in deterministic_input if item]
            if not flags:
                return None, []
            score = self._compute_rule_score(flags)
            return score, flags

        # Dictionary with flags or score
        if isinstance(deterministic_input, dict):
            raw_score = deterministic_input.get("score")
            flags = deterministic_input.get("flags", deterministic_input.get("rules", []))
            if isinstance(flags, str):
                flags = [flags]
            elif not isinstance(flags, list):
                flags = []

            # Extract any boolean flags like restricted_access, speed_anomaly, etc.
            for k, v in deterministic_input.items():
                if isinstance(v, bool) and v and k not in ("score", "flags", "rules"):
                    flags.append(k)

            if raw_score is not None:
                return float(np.clip(float(raw_score), 0.0, 1.0)), flags

            if flags:
                return self._compute_rule_score(flags), flags
            return None, []

        return None, []

    @staticmethod
    def _compute_rule_score(flags: List[str]) -> float:
        """Calculates a deterministic risk contribution based on rule severity."""
        total = 0.0
        for f in flags:
            f_lower = f.lower()
            if "restricted" in f_lower or "unauthorized" in f_lower or "perimeter" in f_lower:
                total += 0.40
            elif "dwell" in f_lower or "unattended" in f_lower or "loitering" in f_lower:
                total += 0.30
            elif "speed" in f_lower or "acceleration" in f_lower or "velocity" in f_lower:
                total += 0.25
            elif "recon" in f_lower or "aerial" in f_lower:
                total += 0.20
            else:
                total += 0.15
        return float(min(1.0, max(0.10, total)))

    def fuse(
        self,
        video_input: Any = None,
        kinematic_input: Any = None,
        deterministic_input: Any = None,
        source_id: str = "camera-01",
        event_id: Optional[str] = None,
        track_id: Optional[str] = None,
        active_tracks_count: int = 1,
        reference_time: Any = None,
        fusion_method: FusionMethod = FusionMethod.RULE_WEIGHTED_HEURISTIC,
    ) -> UnifiedAnomalyEvidence:
        """
        Executes unified evidence fusion across video, kinematic, and deterministic signals.
        Enforces spatial attribution guardrails, temporal drift gating, and missing data safeguards.
        """
        ref_iso, ref_epoch = parse_timestamp_safe(reference_time)

        # 1. Extract signals with explicit provenance
        video_score, video_prov = self.extract_video_signal(video_input, source_id, ref_epoch)
        kin_score, kin_prov, detected_track_id, detected_event_id = self.extract_kinematic_signal(
            kinematic_input, source_id, ref_epoch
        )
        det_score, det_flags = self.extract_deterministic_signal(deterministic_input)

        effective_track_id = track_id or detected_track_id
        effective_event_id = event_id or detected_event_id

        # 2. Determine Spatial & Evidential Association
        association_type, association_reason = self._determine_association(
            video_score=video_score,
            video_prov=video_prov,
            kin_score=kin_score,
            kin_prov=kin_prov,
            track_id=effective_track_id,
            active_tracks_count=active_tracks_count,
        )

        # 3. Gather valid, non-stale signals for fusion
        raw_signals: Dict[str, Optional[float]] = {
            "video_anomaly": video_score if (video_prov.is_available and not video_prov.is_stale) else None,
            "kinematic_anomaly": kin_score if (kin_prov.is_available and not kin_prov.is_stale) else None,
            "deterministic_risk": det_score,
        }

        warnings: List[str] = []
        if video_prov.is_stale:
            warnings.append(f"Video signal flagged stale ({video_prov.staleness_reason}) and excluded from fusion.")
        if kin_prov.is_stale:
            warnings.append(f"Kinematic signal flagged stale ({kin_prov.staleness_reason}) and excluded from fusion.")
        if not video_prov.is_available and video_input is not None:
            warnings.append("Video input provided but anomaly score was unavailable.")
        if not kin_prov.is_available and kinematic_input is not None:
            warnings.append("Kinematic input provided but anomaly score was unavailable.")

        # 4. Execute fusion strategy
        fused_score, weights_applied, summary, contributing_signals = self._execute_fusion(
            raw_signals=raw_signals,
            det_flags=det_flags,
            fusion_method=fusion_method,
            association_type=association_type,
            effective_track_id=effective_track_id,
        )

        # 5. Classify Alert Tier
        if fused_score is None:
            alert_tier = AlertTier.NOMINAL
        elif fused_score < 0.40:
            alert_tier = AlertTier.NOMINAL
        elif fused_score < 0.75:
            alert_tier = AlertTier.ELEVATED_ATTENTION
        else:
            alert_tier = AlertTier.HIGH_ANOMALY

        # 6. Build Explainability Trace
        explainability = ExplainabilityTrace(
            fusion_method=fusion_method.value if isinstance(fusion_method, FusionMethod) else str(fusion_method),
            raw_signals={
                "video_anomaly": video_score,
                "kinematic_anomaly": kin_score,
                "deterministic_risk": det_score,
            },
            weights_applied=weights_applied,
            contributing_signals=contributing_signals,
            summary=summary,
            warnings=warnings,
        )

        evidence_id = f"EV-FUSED-{source_id}-{int(ref_epoch)}-{uuid.uuid4().hex[:6]}"

        return UnifiedAnomalyEvidence(
            evidence_id=evidence_id,
            timestamp_iso=ref_iso,
            epoch_timestamp=ref_epoch,
            source_id=source_id,
            event_id=effective_event_id,
            track_id=effective_track_id,
            association_type=association_type,
            association_reason=association_reason,
            video_anomaly_score=video_score,
            video_provenance=video_prov,
            kinematic_anomaly_score=kin_score,
            kinematic_provenance=kin_prov,
            deterministic_risk_score=det_score,
            deterministic_risk_flags=det_flags,
            fused_ranking_score=fused_score,
            output_label=OUTPUT_LABEL,
            alert_tier=alert_tier,
            fusion_method=fusion_method,
            explainability=explainability,
            calibration_status=CalibrationStatus.UNCALIBRATED_RANKING_SCORE,
            human_review_required=True,
            disclaimer=SYSTEM_DISCLAIMER,
        )

    def _determine_association(
        self,
        video_score: Optional[float],
        video_prov: SignalProvenance,
        kin_score: Optional[float],
        kin_prov: SignalProvenance,
        track_id: Optional[str],
        active_tracks_count: int,
    ) -> Tuple[AssociationType, str]:
        """
        Enforces strict spatial attribution guardrails:
        C3D video features encompass the entire camera FOV and CANNOT be falsely attributed
        to an individual entity track when multiple objects are present.
        """
        has_video = video_score is not None and video_prov.is_available
        has_kin = kin_score is not None and kin_prov.is_available

        if has_video and has_kin:
            if active_tracks_count > 1:
                return (
                    AssociationType.CO_OCCURRING_UNLINKED,
                    (
                        f"Video anomaly score ({video_score:.2f}) represents whole-frame scene context "
                        f"across full camera FOV. Because {active_tracks_count} objects are present, "
                        f"video anomaly CANNOT be attributed to track [{track_id}]. Signals are treated "
                        "as co-occurring without spatial linkage."
                    ),
                )
            else:
                return (
                    AssociationType.CO_OCCURRING_UNLINKED,
                    (
                        f"Single entity track [{track_id}] observed concurrently with scene anomaly. "
                        "Video anomaly reflects whole-camera visual context; kinematic score reflects "
                        "localized trajectory. C3D spatial localization is unverified."
                    ),
                )

        if has_kin and not has_video:
            return (
                AssociationType.TRACK_LEVEL_KINEMATIC,
                f"Track-level kinematic anomaly score derived from localized trajectory of track [{track_id}].",
            )

        if has_video and not has_kin:
            return (
                AssociationType.VIDEO_LEVEL_SCENE,
                "Scene-level video anomaly detection across full camera field of view. No localized entity track associated.",
            )

        return (
            AssociationType.VIDEO_LEVEL_SCENE,
            "No active video or kinematic model signals available.",
        )

    def _execute_fusion(
        self,
        raw_signals: Dict[str, Optional[float]],
        det_flags: List[str],
        fusion_method: FusionMethod,
        association_type: AssociationType,
        effective_track_id: Optional[str],
    ) -> Tuple[Optional[float], Dict[str, float], str, List[str]]:
        """Calculates fused score and compiles explainability trace."""
        contributing: List[str] = []
        video_val = raw_signals.get("video_anomaly")
        kin_val = raw_signals.get("kinematic_anomaly")
        det_val = raw_signals.get("deterministic_risk")

        if video_val is not None:
            contributing.append(f"video_anomaly_score={video_val:.2f} (scene context)")
        if kin_val is not None:
            track_str = f"track [{effective_track_id}]" if effective_track_id else "kinematic trajectory"
            contributing.append(f"kinematic_anomaly_score={kin_val:.2f} ({track_str})")
        if det_flags:
            contributing.append(f"deterministic_rules=[{', '.join(det_flags)}] (score={det_val:.2f})")
        elif det_val is not None:
            contributing.append(f"deterministic_score={det_val:.2f}")

        # If no active signals available
        valid_items = {k: v for k, v in raw_signals.items() if v is not None}
        if not valid_items:
            return (
                None,
                {},
                "No valid active signals available for fusion (all signals missing or stale).",
                ["no_active_signals"],
            )

        # Method 1: INDEPENDENT_VECTOR
        if fusion_method == FusionMethod.INDEPENDENT_VECTOR:
            return (
                None,
                {k: 1.0 for k in valid_items.keys()},
                "Independent evidence vector: signals preserved separately without scalar compression.",
                contributing,
            )

        # Method 2: MAX_EVIDENCE_RANKING
        if fusion_method == FusionMethod.MAX_EVIDENCE_RANKING:
            max_key = max(valid_items, key=lambda k: valid_items[k])
            max_val = valid_items[max_key]
            weights = {k: (1.0 if k == max_key else 0.0) for k in valid_items.keys()}
            summary = (
                f"Max evidence ranking selected peak signal '{max_key}' with score {max_val:.2f}."
            )
            return round(max_val, 4), weights, summary, contributing

        # Method 3: RULE_WEIGHTED_HEURISTIC (Default)
        base_w = {
            "video_anomaly": self.base_weights.get("video", 0.35),
            "kinematic_anomaly": self.base_weights.get("kinematic", 0.40),
            "deterministic_risk": self.base_weights.get("deterministic", 0.25),
        }

        # Dynamically re-normalize weights over available signals
        active_weights = {k: base_w[k] for k in valid_items.keys()}
        weight_sum = sum(active_weights.values())
        if weight_sum <= 0:
            norm_weights = {k: 1.0 / len(active_weights) for k in active_weights}
        else:
            norm_weights = {k: w / weight_sum for k, w in active_weights.items()}

        fused = sum(norm_weights[k] * valid_items[k] for k in valid_items)
        clamped_fused = float(np.clip(fused, 0.0, 1.0))

        breakdown_str = ", ".join(
            f"{k}: {valid_items[k]:.2f} (weight {norm_weights[k]:.2f})"
            for k in valid_items
        )
        summary = (
            f"Rule-weighted heuristic fusion yielded {clamped_fused:.2f} using active signals: [{breakdown_str}]."
        )
        return round(clamped_fused, 4), norm_weights, summary, contributing

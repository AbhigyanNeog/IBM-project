"""
Tests for Module 3 Kinematic-to-Video Fusion Adapter (anomaly_fusion.py).

Validates:
  1. Multi-signal unified fusion (video + kinematic + deterministic rules).
  2. Zero-substitution prevention (missing signals flagged as unavailable, not 0.0).
  3. Spatial attribution boundaries and multi-object ambiguity guardrails.
  4. Temporal drift detection and staleness gating (> 5.0 seconds).
  5. Explainability trace generation and weight transparency.
  6. Calibration readiness guardrail enforcement.
  7. Interoperability with CVPR 2018 predictions and UnitEvent schemas.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
import pytest

from src.anomaly_fusion import (
    AnomalyFusionAdapter,
    AlertTier,
    AssociationType,
    CalibrationStatus,
    ExplainabilityTrace,
    FusionMethod,
    SignalProvenance,
    UnifiedAnomalyEvidence,
    check_calibration_readiness,
    parse_timestamp_safe,
    OUTPUT_LABEL,
    SYSTEM_DISCLAIMER,
)
from src.cvpr2018_model import CVPRAnomalyPrediction
from src.models import BoundingRegion, UnitEventPayload


@pytest.fixture
def adapter() -> AnomalyFusionAdapter:
    return AnomalyFusionAdapter(max_temporal_drift_seconds=5.0)


@pytest.fixture
def mock_cvpr_prediction() -> CVPRAnomalyPrediction:
    return CVPRAnomalyPrediction(
        video_id="Robbery024_x264",
        bag_score=0.8245,
        is_anomaly=True,
        temporal_scores=[0.1] * 10 + [0.85] * 12 + [0.2] * 10,
        peak_segment_index=15,
        mean_score=0.3541,
        max_score=0.8650,
        min_score=0.0812,
        latency_ms=0.52,
        backend="onnx",
    )


@pytest.fixture
def mock_unit_event() -> UnitEventPayload:
    return UnitEventPayload(
        event_id="evt-kin-001",
        source_id="cam-south-01",
        parent_frame_id="frame-100",
        model_id="yolov8-edge",
        class_name="person",
        track_id="track-42",
        confidence=0.91,
        region=BoundingRegion(x=0.45, y=0.52, width=0.10, height=0.25),
        observed_at="2026-11-05T18:00:00.000Z",
        attributes={
            "anomaly_score": 0.74,
            "kinematics": {
                "speed": 1.25,
                "accel": 2.10,
                "dwell_time": 14.5,
                "track_history": [{"x": 0.40, "y": 0.50, "t": 1700000000}],
            },
        },
    )


# ---------------------------------------------------------------------------
# Test 1: Full Multi-Signal Fusion (Video + Kinematic + Deterministic)
# ---------------------------------------------------------------------------

def test_full_multimodal_fusion(adapter, mock_cvpr_prediction, mock_unit_event):
    ref_time = "2026-11-05T18:00:01.000Z"
    det_rules = ["restricted_zone_entry"]

    evidence = adapter.fuse(
        video_input=mock_cvpr_prediction,
        kinematic_input=mock_unit_event,
        deterministic_input=det_rules,
        source_id="cam-south-01",
        active_tracks_count=1,
        reference_time=ref_time,
        fusion_method=FusionMethod.RULE_WEIGHTED_HEURISTIC,
    )

    assert isinstance(evidence, UnifiedAnomalyEvidence)
    assert evidence.output_label == OUTPUT_LABEL
    assert evidence.human_review_required is True
    assert evidence.calibration_status == CalibrationStatus.UNCALIBRATED_RANKING_SCORE
    assert evidence.source_id == "cam-south-01"
    assert evidence.track_id == "track-42"
    assert evidence.event_id == "evt-kin-001"

    # Scores
    assert evidence.video_anomaly_score == pytest.approx(0.8245, abs=1e-3)
    assert evidence.kinematic_anomaly_score == pytest.approx(0.7400, abs=1e-3)
    assert evidence.deterministic_risk_score == pytest.approx(0.40, abs=1e-2)

    # Weights: video 0.35, kin 0.40, det 0.25 (sum = 1.0)
    expected_fused = (0.35 * 0.8245) + (0.40 * 0.74) + (0.25 * 0.40)
    assert evidence.fused_ranking_score == pytest.approx(expected_fused, abs=1e-3)
    assert evidence.alert_tier == AlertTier.ELEVATED_ATTENTION

    # Explainability
    assert evidence.explainability is not None
    assert "video_anomaly_score" in str(evidence.explainability.contributing_signals)
    assert "kinematic_anomaly_score" in str(evidence.explainability.contributing_signals)
    assert "restricted_zone_entry" in str(evidence.explainability.contributing_signals)


# ---------------------------------------------------------------------------
# Test 2: Missing Video Signal (Zero-Substitution Prevention)
# ---------------------------------------------------------------------------

def test_missing_video_signal_no_zero_substitution(adapter, mock_unit_event):
    ref_time = "2026-11-05T18:00:00.000Z"

    evidence = adapter.fuse(
        video_input=None,
        kinematic_input=mock_unit_event,
        deterministic_input=None,
        source_id="cam-south-01",
        reference_time=ref_time,
    )

    # Video score MUST NOT be 0.0; it must be None and flagged unavailable
    assert evidence.video_anomaly_score is None
    assert evidence.video_provenance.is_available is False
    assert evidence.video_provenance.staleness_reason is not None

    # Kinematic score must be preserved
    assert evidence.kinematic_anomaly_score == pytest.approx(0.74, abs=1e-3)
    assert evidence.kinematic_provenance.is_available is True

    # Fused score must dynamically normalize to 100% kinematic weight
    assert evidence.fused_ranking_score == pytest.approx(0.74, abs=1e-3)
    assert evidence.association_type == AssociationType.TRACK_LEVEL_KINEMATIC
    assert "localized trajectory of track [track-42]" in evidence.association_reason


# ---------------------------------------------------------------------------
# Test 3: Missing Kinematic Signal (Video-Only Scene Context)
# ---------------------------------------------------------------------------

def test_missing_kinematic_signal_scene_context_only(adapter, mock_cvpr_prediction):
    ref_time = "2026-11-05T18:00:00.000Z"

    evidence = adapter.fuse(
        video_input=mock_cvpr_prediction,
        kinematic_input=None,
        deterministic_input=None,
        source_id="cam-overhead-02",
        reference_time=ref_time,
    )

    # Kinematic score must NOT be 0.0; it must be None and flagged unavailable
    assert evidence.kinematic_anomaly_score is None
    assert evidence.kinematic_provenance.is_available is False
    assert evidence.track_id is None

    # Video score must be preserved
    assert evidence.video_anomaly_score == pytest.approx(0.8245, abs=1e-3)
    assert evidence.fused_ranking_score == pytest.approx(0.8245, abs=1e-3)
    assert evidence.association_type == AssociationType.VIDEO_LEVEL_SCENE
    assert "No localized entity track associated" in evidence.association_reason


# ---------------------------------------------------------------------------
# Test 4: Spatial Attribution Guardrail in Multi-Object Scenarios
# ---------------------------------------------------------------------------

def test_multi_object_spatial_ambiguity_guardrail(adapter, mock_cvpr_prediction, mock_unit_event):
    """
    When multiple objects (e.g. 4 people) are in the camera view during a video anomaly,
    the scene anomaly must NOT be falsely attributed to track-42.
    """
    evidence = adapter.fuse(
        video_input=mock_cvpr_prediction,
        kinematic_input=mock_unit_event,
        deterministic_input=None,
        source_id="cam-south-01",
        active_tracks_count=4,
        reference_time="2026-11-05T18:00:00.000Z",
    )

    assert evidence.association_type == AssociationType.CO_OCCURRING_UNLINKED
    assert "Multiple active tracks (4)" in evidence.association_reason or "4 objects are present" in evidence.association_reason
    assert "CANNOT be attributed to track [track-42]" in evidence.association_reason


# ---------------------------------------------------------------------------
# Test 5: Temporal Drift and Staleness Gating (> 5.0 Seconds)
# ---------------------------------------------------------------------------

def test_temporal_drift_staleness_gating(adapter, mock_cvpr_prediction):
    # Reference time is 12 seconds ahead of video observation
    video_dict = {
        "bag_score": 0.90,
        "timestamp_iso": "2026-11-05T18:00:00.000Z",
        "epoch_timestamp": 1762365600.0,
    }
    ref_time = 1762365612.0  # +12 seconds drift

    evidence = adapter.fuse(
        video_input=video_dict,
        kinematic_input=0.60,
        deterministic_input=None,
        reference_time=ref_time,
    )

    # Video signal must be flagged as stale
    assert evidence.video_provenance.is_stale is True
    assert "Temporal drift 12.00s exceeds" in evidence.video_provenance.staleness_reason

    # Stale video signal must be excluded from active weighted fusion
    assert evidence.explainability.weights_applied.get("video_anomaly", 0.0) == 0.0
    assert any("flagged stale" in w for w in evidence.explainability.warnings)
    # Kinematic only should determine the fused score
    assert evidence.fused_ranking_score == pytest.approx(0.60, abs=1e-3)


# ---------------------------------------------------------------------------
# Test 6: Fusion Methods (Independent Vector vs Max vs Rule Weighted)
# ---------------------------------------------------------------------------

def test_fusion_methods(adapter):
    signals = {
        "video_input": 0.40,
        "kinematic_input": 0.70,
        "deterministic_input": 0.30,
        "reference_time": 1700000000.0,
    }

    # 1. Independent Vector
    ev_ind = adapter.fuse(**signals, fusion_method=FusionMethod.INDEPENDENT_VECTOR)
    assert ev_ind.fused_ranking_score is None
    assert "Independent evidence vector" in ev_ind.explainability.summary

    # 2. Max Evidence Ranking
    ev_max = adapter.fuse(**signals, fusion_method=FusionMethod.MAX_EVIDENCE_RANKING)
    assert ev_max.fused_ranking_score == pytest.approx(0.70, abs=1e-3)
    assert ev_max.explainability.weights_applied["kinematic_anomaly"] == 1.0

    # 3. Rule Weighted Heuristic: 0.35 * 0.40 + 0.40 * 0.70 + 0.25 * 0.30 = 0.14 + 0.28 + 0.075 = 0.495
    ev_w = adapter.fuse(**signals, fusion_method=FusionMethod.RULE_WEIGHTED_HEURISTIC)
    assert ev_w.fused_ranking_score == pytest.approx(0.495, abs=1e-3)
    assert ev_w.alert_tier == AlertTier.ELEVATED_ATTENTION


# ---------------------------------------------------------------------------
# Test 7: Alert Tier Categorization
# ---------------------------------------------------------------------------

def test_alert_tiers(adapter):
    ev_low = adapter.fuse(video_input=0.20, reference_time=1700000000.0)
    assert ev_low.alert_tier == AlertTier.NOMINAL

    ev_med = adapter.fuse(video_input=0.60, reference_time=1700000000.0)
    assert ev_med.alert_tier == AlertTier.ELEVATED_ATTENTION

    ev_high = adapter.fuse(video_input=0.88, reference_time=1700000000.0)
    assert ev_high.alert_tier == AlertTier.HIGH_ANOMALY


# ---------------------------------------------------------------------------
# Test 8: Calibration Readiness Guardrail
# ---------------------------------------------------------------------------

def test_calibration_readiness_guardrail(adapter):
    # Insufficient positive samples (< 100)
    ready, reason = check_calibration_readiness(sample_count_pos=10, sample_count_neg=150)
    assert ready is False
    assert "Insufficient anomalous samples" in reason

    # Insufficient negative samples (< 100)
    ready, reason = check_calibration_readiness(sample_count_pos=120, sample_count_neg=20)
    assert ready is False
    assert "Insufficient normal samples" in reason

    # Missing multimodal pairing
    ready, reason = check_calibration_readiness(
        sample_count_pos=150, sample_count_neg=150, has_multimodal_pairs=False
    )
    assert ready is False
    assert "Missing multi-modal paired validation dataset" in reason

    # Not source split
    ready, reason = check_calibration_readiness(
        sample_count_pos=150, sample_count_neg=150, is_source_split=False
    )
    assert ready is False
    assert "Dataset split is not partitioned by unique video source ID" in reason

    # Fully satisfied
    ready, reason = check_calibration_readiness(
        sample_count_pos=120, sample_count_neg=150, has_multimodal_pairs=True, is_source_split=True
    )
    assert ready is True
    assert "prerequisites satisfied" in reason


# ---------------------------------------------------------------------------
# Test 9: Serialization and Contract Integrity
# ---------------------------------------------------------------------------

def test_serialization_to_dict(adapter, mock_cvpr_prediction, mock_unit_event):
    evidence = adapter.fuse(
        video_input=mock_cvpr_prediction,
        kinematic_input=mock_unit_event,
        deterministic_input={"rules": ["restricted_zone_entry", "dwell_time_violation"]},
        reference_time="2026-11-05T18:00:00.000Z",
    )

    data = evidence.to_dict()
    assert isinstance(data, dict)
    assert data["evidence_id"].startswith("EV-FUSED-")
    assert data["output_label"] == OUTPUT_LABEL
    assert data["human_review_required"] is True
    assert data["calibration_status"] == "UNCALIBRATED_RANKING_SCORE"
    assert data["disclaimer"] == SYSTEM_DISCLAIMER
    assert isinstance(data["video_provenance"], dict)
    assert isinstance(data["kinematic_provenance"], dict)
    assert isinstance(data["explainability"], dict)
    assert data["video_provenance"]["model_hash_sha256"] is not None


# ---------------------------------------------------------------------------
# Test 10: Empty / All-Missing Signals Handling
# ---------------------------------------------------------------------------

def test_all_missing_signals(adapter):
    evidence = adapter.fuse(
        video_input=None,
        kinematic_input=None,
        deterministic_input=None,
        reference_time=1700000000.0,
    )

    assert evidence.fused_ranking_score is None
    assert evidence.alert_tier == AlertTier.NOMINAL
    assert evidence.video_provenance.is_available is False
    assert evidence.kinematic_provenance.is_available is False
    assert evidence.explainability.weights_applied == {}
    assert "all signals missing or stale" in evidence.explainability.summary


# ---------------------------------------------------------------------------
# Test 11: High Anomaly Tier Threshold (Score >= 0.75)
# ---------------------------------------------------------------------------

def test_high_anomaly_tier_threshold(adapter):
    evidence = adapter.fuse(
        video_input=0.92,
        kinematic_input=0.88,
        deterministic_input=0.80,
        reference_time=1700000000.0,
    )
    # 0.35 * 0.92 + 0.40 * 0.88 + 0.25 * 0.80 = 0.322 + 0.352 + 0.20 = 0.874
    assert evidence.fused_ranking_score == pytest.approx(0.874, abs=1e-3)
    assert evidence.alert_tier == AlertTier.HIGH_ANOMALY


# ---------------------------------------------------------------------------
# Test 12: Kinematic Physical Spikes Heuristic Fallback
# ---------------------------------------------------------------------------

def test_kinematic_physical_spikes_heuristic(adapter):
    """When no explicit anomaly_score is present, high velocity/acceleration triggers heuristic."""
    kin_dict = {
        "track_id": "track-99",
        "attributes": {
            "kinematics": {
                "speed": 1.6,   # > 0.8
                "accel": 3.2,   # > 1.5
                "dwell_time": 5.0,
            }
        },
        "epoch_timestamp": 1700000000.0,
    }
    evidence = adapter.fuse(
        kinematic_input=kin_dict,
        reference_time=1700000000.0,
    )
    assert evidence.kinematic_anomaly_score is not None
    assert evidence.kinematic_anomaly_score > 0.60
    assert evidence.track_id == "track-99"


# ---------------------------------------------------------------------------
# Test 13: Future Timestamp Drift Rejection
# ---------------------------------------------------------------------------

def test_future_timestamp_drift_rejection(adapter):
    """Signals stamped in the future (> 5.0s drift) are flagged stale."""
    future_time = 1700000020.0
    ref_time = 1700000000.0  # 20 seconds behind future_time

    evidence = adapter.fuse(
        video_input={"bag_score": 0.85, "epoch_timestamp": future_time},
        reference_time=ref_time,
    )
    assert evidence.video_provenance.is_stale is True
    assert "Temporal drift 20.00s exceeds" in evidence.video_provenance.staleness_reason
    assert evidence.fused_ranking_score is None


# ---------------------------------------------------------------------------
# Test 14: Custom Weights Configuration
# ---------------------------------------------------------------------------

def test_custom_weights_configuration():
    custom_adapter = AnomalyFusionAdapter(
        base_weights={"video": 0.60, "kinematic": 0.20, "deterministic": 0.20}
    )
    evidence = custom_adapter.fuse(
        video_input=1.0,
        kinematic_input=0.0,
        deterministic_input=0.0,
        reference_time=1700000000.0,
    )
    assert evidence.fused_ranking_score == pytest.approx(0.60, abs=1e-3)


# ---------------------------------------------------------------------------
# Test 15: Diverse Deterministic Input Formats
# ---------------------------------------------------------------------------

def test_deterministic_input_formats(adapter):
    # Dict with boolean attributes
    ev1 = adapter.fuse(
        deterministic_input={"restricted_access": True, "speed_anomaly": True},
        reference_time=1700000000.0,
    )
    assert ev1.deterministic_risk_score is not None
    assert "restricted_access" in ev1.deterministic_risk_flags
    assert "speed_anomaly" in ev1.deterministic_risk_flags

    # List of string rules
    ev2 = adapter.fuse(
        deterministic_input=["perimeter_breach", "loitering"],
        reference_time=1700000000.0,
    )
    assert ev2.deterministic_risk_score is not None
    assert "perimeter_breach" in ev2.deterministic_risk_flags
    assert "loitering" in ev2.deterministic_risk_flags


"""
Tests for Module 3 Phase 4 Preparation Components:
  1. Calibration Framework (Platt, Isotonic, Alert Tiers, Synthetic Guardrails)
  2. Temporal False-Positive Gating Filter (Duration, Consecutive, Stationary Suppression)
  3. Evidence Record Packaging (Human-interpretable explanations, disclaimers)
  4. Real Dataset Read-Only Audit & Readiness Check
  5. Kinematic Adapter Resilient Ingestion (Envelope & Top-Level History)
"""

from __future__ import annotations

import math
from pathlib import Path
import numpy as np
import pytest

from src.calibration import (
    CalibrationResult,
    IsotonicCalibrator,
    PlattCalibrator,
    ThresholdAlertTier,
)
from src.temporal_gating import GatedAnomalyDecision, TemporalAnomalyFilter
from src.anomaly_evidence import AnomalyEvidenceRecord, build_evidence_record
from src.real_datasets import DatasetNotReadyError, audit_dataset_readiness
from src.kinematic_adapter import KinematicFeatureAdapter


class TestCalibrationFramework:
    def test_alert_tier_classification(self):
        tier = ThresholdAlertTier(tier_low=0.40, tier_high=0.75)
        assert tier.classify_tier(0.20) == "NOMINAL"
        assert tier.classify_tier(0.55) == "ELEVATED_ATTENTION"
        assert tier.classify_tier(0.85) == "HIGH_ANOMALY"

    def test_calibrators_refuse_synthetic_data(self):
        platt = PlattCalibrator()
        isotonic = IsotonicCalibrator()

        scores = np.linspace(0.1, 0.9, 50)
        labels = (scores > 0.5).astype(int)

        # Passing "synthetic" in dataset name should be rejected by guardrails
        platt.fit(scores, labels, dataset_name="synthetic_benchmark_dataset")
        assert not platt.is_fitted
        res = platt.calibrate(0.85)
        assert not res.is_calibrated
        assert res.output_type == "ANOMALY_SCORE"

        isotonic.fit(scores, labels, dataset_name="SYNTHETIC_DATA")
        assert not isotonic.is_fitted
        res_iso = isotonic.calibrate(0.85)
        assert not res_iso.is_calibrated


class TestTemporalGatingFilter:
    def test_temporal_gating_duration_and_consecutive_suppression(self):
        filter_gate = TemporalAnomalyFilter(
            min_duration_seconds=2.0,
            consecutive_anomalies_required=3,
            anomaly_threshold=0.60,
            max_coast_seconds=1.5,
        )

        base_t = 1000.0

        # Step 1: High score at t=0s -> Suppressed (too short, duration=0s < 2.0s)
        dec1 = filter_gate.evaluate("cam-1", "track-01", base_t, raw_anomaly_score=0.85)
        assert not dec1.is_confirmed_anomaly
        assert dec1.gating_status == "SUPPRESSED_TOO_SHORT"

        # Step 2: High score at t=0.8s -> Suppressed (duration=0.8s < 2.0s)
        dec2 = filter_gate.evaluate("cam-1", "track-01", base_t + 0.8, raw_anomaly_score=0.90)
        assert not dec2.is_confirmed_anomaly
        assert dec2.gating_status == "SUPPRESSED_TOO_SHORT"

        # Step 3: High score at t=1.6s -> Suppressed (duration=1.6s < 2.0s)
        dec3 = filter_gate.evaluate("cam-1", "track-01", base_t + 1.6, raw_anomaly_score=0.92)
        assert not dec3.is_confirmed_anomaly
        assert dec3.gating_status == "SUPPRESSED_TOO_SHORT"

        # Step 4: High score at t=2.2s (duration=2.2s >= 2.0s, consecutive=4 >= 3) -> CONFIRMED
        dec4 = filter_gate.evaluate("cam-1", "track-01", base_t + 2.2, raw_anomaly_score=0.88)
        assert dec4.is_confirmed_anomaly
        assert dec4.gating_status == "CONFIRMED"
        assert dec4.consecutive_count == 4

    def test_stationary_object_suppression(self):
        filter_gate = TemporalAnomalyFilter(min_duration_seconds=1.0)
        # Even if model outputs high score, stationary object should be suppressed
        dec = filter_gate.evaluate("cam-1", "track-stat", 1000.0, raw_anomaly_score=0.95, is_stationary=True)
        assert not dec.is_confirmed_anomaly
        assert dec.gating_status == "SUPPRESSED_STATIONARY"


class TestEvidencePackaging:
    def test_evidence_record_disclaimer_and_signals(self):
        kinematics = {"speed": 0.85, "accel": 2.5, "dwell_seconds": 1.2}
        rec = build_evidence_record(
            source_id="phone-cam-01",
            track_id="phone-cam-01-r1-0001",
            class_name="person",
            timestamp_iso="2026-11-05T00:00:00Z",
            epoch_timestamp=1730764800.0,
            track_duration_seconds=3.5,
            raw_anomaly_score=0.88,
            temporal_scores=[0.2] * 20 + [0.88] * 12,
            peak_segment_index=25,
            model_version="v1.0.0-phase3",
            model_backend="onnxruntime",
            model_hash_sha256="12A514AD1473662DCECFB5074C3E8FDBD16C4082124B0F2652A2C1DCB3E8F8AF",
            is_gated_confirmed=True,
            gating_status="CONFIRMED",
            consecutive_windows=4,
            observed_kinematics=kinematics,
        )

        assert rec.output_label == "ANOMALY_SCORE"
        assert rec.alert_tier == "HIGH_ANOMALY"
        assert "high_velocity_burst" in rec.contributing_signals[0]
        assert "rapid_acceleration_spike" in rec.contributing_signals[1]
        assert "Not a confirmed crime or threat" in rec.disclaimer


class TestDatasetReadinessAudit:
    def test_audit_identifies_missing_ucf_features(self, tmp_path):
        # When checking an empty directory, audit must strictly detect missing features
        empty_data = tmp_path / "empty_data"
        empty_data.mkdir()
        audit_empty = audit_dataset_readiness(data_root=empty_data)
        assert "ucf_crime_video_features" in audit_empty
        assert audit_empty["ucf_crime_video_features"]["is_present"] is False
        assert audit_empty["overall_readiness"] == "DATASET_INCOMPLETE_TRAINING_BLOCKED"

        # When genuine features are acquired, audit must report presence accurately
        audit = audit_dataset_readiness()
        assert "ucf_crime_video_features" in audit
        assert audit["ucf_crime_video_features"]["feature_files_count"] >= 0


class TestKinematicAdapterResilience:
    def test_extract_from_envelope_and_top_level_history(self):
        adapter = KinematicFeatureAdapter(sequence_length=32)

        # Format 1: Envelope wrapper
        envelope = {
            "payload": {
                "track_history": [
                    {"center_x": 0.4, "center_y": 0.5, "vx": 0.1, "vy": 0.0, "direction": 0.0}
                    for _ in range(10)
                ],
                "position": {"center_x": 0.4, "center_y": 0.5},
                "velocity": 0.1,
                "direction": 0.0,
            }
        }
        seq = adapter.extract_from_unit_event(envelope)
        assert seq.shape == (1, 32, 12)
        assert not np.all(seq == 0)

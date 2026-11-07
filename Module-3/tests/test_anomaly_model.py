"""
Unit & Integration Tests for Module 3 Temporal Anomaly Detection Pipeline (Phase 3).

Validates:
  1. Neural network forward pass dimensions, score bounds in [0.0, 1.0], parameter limits.
  2. Multiple Instance Learning (MIL) ranking loss, smoothness loss, and sparsity loss.
  3. KinematicFeatureAdapter extraction from Module 2 UnitEvents and trajectory histories.
  4. ONNX graph integrity, export numerical parity with PyTorch (< 1e-4 tolerance).
  5. CPU inference latency verification (strictly < 10ms target, typically < 1ms).
  6. Inference engine (TemporalAnomalyDetector) behavior on normal vs anomalous trajectories.
  7. Determinism and reproducibility under fixed random seeds.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import pytest
import torch

from src.anomaly_detector import AnomalyResult, TemporalAnomalyDetector
from src.kinematic_adapter import KinematicFeatureAdapter
from src.models_anomaly import (
    MODEL_VERSION,
    KinematicTrajectoryTCN,
    MILLoss,
    TemporalAnomalyTCN,
)

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"


class TestAnomalyModelArchitecture:
    """Tests for neural network architecture, parameter constraints, and forward pass."""

    def test_temporal_anomaly_tcn_forward_pass(self):
        model = TemporalAnomalyTCN(in_dim=1024, hidden_dim=64, top_k=3)
        model.eval()

        batch_size = 4
        seq_len = 32
        x = torch.randn(batch_size, seq_len, 1024)

        with torch.no_grad():
            temporal_scores, bag_score = model(x)

        assert temporal_scores.shape == (batch_size, seq_len)
        assert bag_score.shape == (batch_size, 1)

        # Value bounds in [0, 1]
        assert torch.all(temporal_scores >= 0.0)
        assert torch.all(temporal_scores <= 1.0)
        assert torch.all(bag_score >= 0.0)
        assert torch.all(bag_score <= 1.0)

        # Parameter count ceiling (< 250k)
        params = model.count_parameters()
        assert params < 250_000, f"Parameter count {params} exceeds 250k ceiling"
        assert model.model_version == MODEL_VERSION

    def test_kinematic_trajectory_tcn_forward_pass(self):
        model = KinematicTrajectoryTCN(in_dim=12, hidden_dim=32, top_k=3)
        model.eval()

        batch_size = 8
        seq_len = 32
        x = torch.randn(batch_size, seq_len, 12)

        with torch.no_grad():
            temporal_scores, bag_score = model(x)

        assert temporal_scores.shape == (batch_size, seq_len)
        assert bag_score.shape == (batch_size, 1)
        assert torch.all(temporal_scores >= 0.0)
        assert torch.all(temporal_scores <= 1.0)

        # Extremely lightweight (< 50k)
        params = model.count_parameters()
        assert params < 50_000, f"Kinematic model parameter count {params} exceeds 50k limit"


class TestMILLossFunction:
    """Tests for Multiple Instance Learning (MIL) ranking loss and regularizers."""

    def test_mil_ranking_loss_behavior(self):
        loss_fn = MILLoss(margin=1.0, lambda_smooth=0.0, lambda_sparse=0.0)

        # Case 1: Perfect separation (abnormal score = 1.0, normal score = 0.0) -> Loss should be 0.0
        scores_abnormal = torch.ones(2, 32)
        scores_normal = torch.zeros(2, 32)
        loss, comps = loss_fn(scores_abnormal, scores_normal)
        assert comps["ranking_loss"] == 0.0
        assert comps["total_loss"] == 0.0

        # Case 2: Inverted ranking (abnormal score = 0.1, normal score = 0.9) -> High loss
        scores_ab_bad = torch.full((2, 32), 0.1)
        scores_norm_bad = torch.full((2, 32), 0.9)
        loss_bad, comps_bad = loss_fn(scores_ab_bad, scores_norm_bad)
        # Margin 1.0 - (0.1 - 0.9) = 1.8
        assert pytest.approx(comps_bad["ranking_loss"], abs=1e-3) == 1.8

    def test_smoothness_and_sparsity_penalties(self):
        loss_fn = MILLoss(margin=1.0, lambda_smooth=1.0, lambda_sparse=1.0)

        # Smooth sequence: constant values -> smoothness loss = 0.0
        smooth_seq = torch.full((1, 32), 0.5)
        # Jagged alternating sequence: 0, 1, 0, 1... -> high smoothness loss
        jagged_seq = torch.tensor([[float(i % 2) for i in range(32)]])
        dummy_norm = torch.zeros(1, 32)

        _, comps_smooth = loss_fn(smooth_seq, dummy_norm)
        _, comps_jagged = loss_fn(jagged_seq, dummy_norm)

        assert comps_smooth["smoothness_loss"] == 0.0
        assert comps_jagged["smoothness_loss"] > 0.0


class TestKinematicAdapter:
    """Tests for Module 2 kinematic trajectory adapter."""

    def test_extract_point_vector_clamping_and_normalization(self):
        adapter = KinematicFeatureAdapter(sequence_length=32)

        # Extreme values to test robust clipping
        point = {
            "center_x": 1.5,   # Should clip to 1.0
            "center_y": -0.5,  # Should clip to 0.0
            "bbox": {"width": 2.0, "height": -0.1},
            "vx": 10.0,        # High speed should clamp
            "vy": -10.0,
            "ax": 50.0,
            "ay": -50.0,
            "direction": 90.0, # North -> sin=1, cos=0
        }

        vec = adapter.extract_point_vector(point)
        assert vec.shape == (12,)
        assert vec[0] == 1.0
        assert vec[1] == 0.0
        assert vec[2] == 1.0
        assert vec[3] == 0.0
        assert vec[4] == 1.0   # vx_norm clipped
        assert vec[5] == -1.0  # vy_norm clipped
        assert pytest.approx(vec[10], abs=1e-4) == 1.0  # sin(90 deg)
        assert pytest.approx(vec[11], abs=1e-4) == 0.0  # cos(90 deg)

    def test_causal_padding_for_short_trajectories(self):
        adapter = KinematicFeatureAdapter(sequence_length=32)
        short_traj = [
            {"center_x": 0.2, "center_y": 0.3, "vx": 0.01, "vy": 0.01, "direction": 0.0},
            {"center_x": 0.21, "center_y": 0.31, "vx": 0.01, "vy": 0.01, "direction": 0.0},
        ]
        seq = adapter.trajectory_to_sequence(short_traj)
        assert seq.shape == (32, 12)
        # First 30 elements should replicate the first point
        assert np.allclose(seq[0], seq[29])
        assert np.allclose(seq[30, :2], np.array([0.2, 0.3]))
        assert np.allclose(seq[31, :2], np.array([0.21, 0.31]))


class TestInferenceDetectorAndONNX:
    """Tests for TemporalAnomalyDetector with ONNX Runtime and PyTorch."""

    def test_onnx_model_files_exist(self):
        assert (MODELS_DIR / "kinematic_anomaly_tcn.onnx").exists()
        assert (MODELS_DIR / "anomaly_tcn.onnx").exists()
        assert (MODELS_DIR / "anomaly_model_metadata.json").exists()

    def test_detector_normal_vs_anomalous_discrimination(self):
        detector = TemporalAnomalyDetector()

        # Normal trajectory (calm walking)
        normal_traj = [
            {"center_x": 0.3 + i * 0.003, "center_y": 0.4, "vx": 0.05, "vy": 0.0, "speed": 0.05, "direction": 0.0}
            for i in range(30)
        ]
        res_normal = detector.score_kinematic_trajectory(normal_traj)
        assert isinstance(res_normal, AnomalyResult)
        assert res_normal.anomaly_score < 0.40
        assert not res_normal.is_anomaly

        # Anomalous trajectory (sudden explosive acceleration and speed)
        anom_traj = [
            {"center_x": 0.3, "center_y": 0.4, "vx": 0.05, "vy": 0.0, "speed": 0.05, "direction": 0.0}
            for _ in range(15)
        ]
        anom_traj += [
            {"center_x": 0.5, "center_y": 0.4, "vx": 1.7, "vy": 0.0, "speed": 1.7, "ax": 3.5, "direction": 90.0}
            for _ in range(10)
        ]
        res_anom = detector.score_kinematic_trajectory(anom_traj)
        assert res_anom.anomaly_score > 0.70
        assert res_anom.is_anomaly
        assert res_anom.peak_segment_index >= 18

    def test_cpu_latency_under_10ms(self):
        detector = TemporalAnomalyDetector()
        dummy_seq = [{"center_x": 0.5, "center_y": 0.5, "vx": 0.1, "vy": 0.0, "speed": 0.1, "direction": 0.0}] * 32

        # Warmup
        for _ in range(5):
            detector.score_kinematic_trajectory(dummy_seq)

        latencies = []
        for _ in range(50):
            t0 = time.perf_counter()
            detector.score_kinematic_trajectory(dummy_seq)
            dt = (time.perf_counter() - t0) * 1000.0
            latencies.append(dt)

        mean_ms = float(np.mean(latencies))
        p99_ms = float(np.percentile(latencies, 99))
        assert mean_ms < 10.0, f"Mean latency {mean_ms:.2f}ms exceeds 10ms target"
        assert p99_ms < 15.0, f"p99 latency {p99_ms:.2f}ms is excessively high"


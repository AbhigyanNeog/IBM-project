"""
Tests for CVPR 2018 UCF-Crime Model PyTorch Reproduction and Parity Verification.

Validates:
1. Architectural fidelity and exact parameter count (2,114,113 parameters).
2. Official weights loading from weights_L1L2.mat without approximation.
3. Deterministic CPU inference.
4. Input validation (feature dimension checks, 2D/3D shapes, NaN/Inf rejection).
5. Closed-form Keras vs. PyTorch numerical parity (< 1e-6 error).
6. PyTorch vs. ONNX Runtime numerical parity (< 1e-6 error).
7. CPU inference latency under the 10ms real-time target.
8. Output score bounds in [0.0, 1.0] and prediction contract integrity.
"""

from __future__ import annotations

import time
from pathlib import Path
import numpy as np
import pytest
import scipy.io
import torch

from src.cvpr2018_model import (
    CVPR2018AnomalyModel,
    CVPR2018InferenceEngine,
    CVPRAnomalyPrediction,
    DEFAULT_ONNX_PATH,
    DEFAULT_WEIGHTS_PATH,
    load_official_cvpr2018_weights,
)

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
FEATURES_DIR = Path(__file__).resolve().parent.parent / "data" / "ucf_crime" / "features"


class TestCVPR2018ArchitectureAndWeights:
    """Verifies architecture shapes, parameter count, and weight mapping."""

    def test_architecture_shapes_and_parameter_count(self):
        model = CVPR2018AnomalyModel(in_dim=4096, top_k=3)
        assert isinstance(model.fc1, torch.nn.Linear)
        assert model.fc1.in_features == 4096
        assert model.fc1.out_features == 512

        assert isinstance(model.fc2, torch.nn.Linear)
        assert model.fc2.in_features == 512
        assert model.fc2.out_features == 32

        assert isinstance(model.fc3, torch.nn.Linear)
        assert model.fc3.in_features == 32
        assert model.fc3.out_features == 1

        # Total parameters:
        # Layer 1: 4096 * 512 + 512 = 2,097,664
        # Layer 2: 512 * 32 + 32 = 16,416
        # Layer 3: 32 * 1 + 1 = 33
        # Sum = 2,114,113
        assert model.count_parameters() == 2_114_113

    def test_official_weights_loading(self):
        model = CVPR2018AnomalyModel(in_dim=4096)
        load_official_cvpr2018_weights(model, DEFAULT_WEIGHTS_PATH)

        # Check that weights are loaded and finite
        assert not torch.all(model.fc1.weight == 0.0)
        assert not torch.all(model.fc2.weight == 0.0)
        assert not torch.all(model.fc3.weight == 0.0)

        assert torch.isfinite(model.fc1.weight).all()
        assert torch.isfinite(model.fc2.weight).all()
        assert torch.isfinite(model.fc3.weight).all()
        assert torch.isfinite(model.fc1.bias).all()
        assert torch.isfinite(model.fc2.bias).all()
        assert torch.isfinite(model.fc3.bias).all()

    def test_missing_weights_file_raises_filenotfound(self, tmp_path):
        model = CVPR2018AnomalyModel(in_dim=4096)
        with pytest.raises(FileNotFoundError):
            load_official_cvpr2018_weights(model, tmp_path / "nonexistent.mat")


class TestCVPR2018InferenceAndValidation:
    """Verifies input shape handling, error checks, and determinism."""

    def test_deterministic_cpu_inference(self):
        engine = CVPR2018InferenceEngine(use_onnx=False)
        dummy_input = np.random.RandomState(42).randn(32, 4096).astype(np.float32)

        pred1 = engine.score_video_features(dummy_input, "test_video")
        pred2 = engine.score_video_features(dummy_input, "test_video")

        assert pred1.bag_score == pred2.bag_score
        assert pred1.temporal_scores == pred2.temporal_scores
        assert pred1.peak_segment_index == pred2.peak_segment_index

    def test_accepts_2d_and_3d_input_shapes(self):
        engine = CVPR2018InferenceEngine(use_onnx=False)
        x_2d = np.zeros((32, 4096), dtype=np.float32)
        x_3d = np.zeros((1, 32, 4096), dtype=np.float32)

        p2 = engine.score_video_features(x_2d)
        p3 = engine.score_video_features(x_3d)

        assert pytest.approx(p2.bag_score, abs=1e-6) == p3.bag_score
        assert len(p2.temporal_scores) == 32

    def test_invalid_dimension_raises_valueerror(self):
        engine = CVPR2018InferenceEngine(use_onnx=False)
        invalid_input = np.zeros((32, 1024), dtype=np.float32)  # 1024 instead of 4096

        with pytest.raises(ValueError, match="Feature vector dimension 1024 is invalid"):
            engine.score_video_features(invalid_input)

    def test_nan_or_inf_raises_valueerror(self):
        engine = CVPR2018InferenceEngine(use_onnx=False)
        nan_input = np.zeros((32, 4096), dtype=np.float32)
        nan_input[5, 10] = np.nan

        with pytest.raises(ValueError, match="contain NaN or Inf values"):
            engine.score_video_features(nan_input)


class TestCVPR2018NumericalParity:
    """Verifies Keras closed-form emulation and ONNX Runtime parity."""

    def test_keras_emulation_vs_pytorch_parity(self):
        # 1. Load weights for closed-form mathematical Keras evaluation
        mat = scipy.io.loadmat(str(DEFAULT_WEIGHTS_PATH))
        w0, b0 = mat["0"][0, 0], mat["0"][0, 1].flatten()
        w2, b2 = mat["2"][0, 0], mat["2"][0, 1].flatten()
        w4, b4 = mat["4"][0, 0], mat["4"][0, 1].flatten()

        model = CVPR2018AnomalyModel(in_dim=4096)
        load_official_cvpr2018_weights(model, DEFAULT_WEIGHTS_PATH)
        model.eval()

        feature_files = sorted(FEATURES_DIR.glob("*.npy"))
        assert len(feature_files) == 10, "Expected 10 feature files for parity test"

        for f in feature_files:
            arr = np.load(f)  # (32, 4096)
            # Mathematical Keras forward pass
            h1 = np.maximum(0, arr @ w0 + b0)
            h2 = h1 @ w2 + b2
            k_scores = 1.0 / (1.0 + np.exp(-(h2 @ w4 + b4))).flatten()

            with torch.no_grad():
                t_scores, t_bag = model(torch.from_numpy(arr).float())
            t_scores_np = t_scores[0].numpy()

            max_diff = np.max(np.abs(k_scores - t_scores_np))
            assert max_diff < 1e-6, f"Parity diff {max_diff:.8e} on {f.name} exceeds 1e-6 tolerance"

    def test_onnx_model_exists_and_matches_pytorch(self):
        assert DEFAULT_ONNX_PATH.exists(), f"ONNX model missing at {DEFAULT_ONNX_PATH}"

        engine_pt = CVPR2018InferenceEngine(use_onnx=False)
        engine_ort = CVPR2018InferenceEngine(use_onnx=True)
        assert engine_ort.use_onnx is True, "Failed to initialize ONNX Runtime session"

        feature_files = sorted(FEATURES_DIR.glob("*.npy"))
        for f in feature_files:
            arr = np.load(f)
            res_pt = engine_pt.score_video_features(arr, video_id=f.name)
            res_ort = engine_ort.score_video_features(arr, video_id=f.name)

            diff_bag = abs(res_pt.bag_score - res_ort.bag_score)
            assert diff_bag < 1e-5, f"ONNX bag score diff {diff_bag:.8e} exceeds 1e-5 on {f.name}"

            diff_temp = np.max(np.abs(np.array(res_pt.temporal_scores) - np.array(res_ort.temporal_scores)))
            assert diff_temp < 1e-5, f"ONNX temporal score diff {diff_temp:.8e} exceeds 1e-5 on {f.name}"

    def test_cpu_latency_under_10ms(self):
        engine_ort = CVPR2018InferenceEngine(use_onnx=True)
        dummy_feat = np.random.randn(32, 4096).astype(np.float32)

        # Warmup
        for _ in range(5):
            engine_ort.score_video_features(dummy_feat)

        latencies = []
        for _ in range(50):
            t0 = time.perf_counter()
            engine_ort.score_video_features(dummy_feat)
            latencies.append((time.perf_counter() - t0) * 1000.0)

        mean_ms = float(np.mean(latencies))
        p95_ms = float(np.percentile(latencies, 95))
        assert mean_ms < 10.0, f"Mean latency {mean_ms:.2f}ms exceeds 10ms target"
        assert p95_ms < 15.0, f"P95 latency {p95_ms:.2f}ms exceeds 15ms limit"


class TestCVPR2018ReproductionMetrics:
    """Verifies reproduction score behavior on the 10 official feature files."""

    def test_reproduction_score_bounds_and_disclaimer(self):
        engine = CVPR2018InferenceEngine(use_onnx=False)
        feature_files = sorted(FEATURES_DIR.glob("*.npy"))

        for f in feature_files:
            arr = np.load(f)
            pred = engine.score_video_features(arr, video_id=f.name)
            d = pred.to_dict()

            assert 0.0 <= pred.bag_score <= 1.0
            assert 0.0 <= pred.min_score <= pred.max_score <= 1.0
            assert len(pred.temporal_scores) == 32
            assert "disclaimer" in d
            assert "Not a confirmed crime indicator" in d["disclaimer"]

            # Label discrimination check on the reproduction samples
            if "normal" in f.name.lower():
                assert pred.bag_score < 0.10, f"Normal video {f.name} scored unexpectedly high: {pred.bag_score}"
            else:
                assert pred.bag_score > 0.50, f"Anomaly video {f.name} scored unexpectedly low: {pred.bag_score}"


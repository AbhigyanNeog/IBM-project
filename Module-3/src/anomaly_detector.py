"""
Temporal Anomaly Detector Inference Interface for NEXORA Module 3.

Provides a self-contained, high-performance inference engine for:
  1. Module 2 ByteTrack Kinematic Trajectory Anomaly Scoring
  2. Video Segment Feature Anomaly Scoring (I3D / UCF-Crime representations)

Supports both ONNX Runtime (default, ultra-low latency < 1ms) and PyTorch backends.
Maintains a strict decoupling boundary from live Module 3 risk scoring until Phase 4.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

try:
    import onnxruntime as ort
    HAS_ORT = True
except ImportError:
    HAS_ORT = False

try:
    import torch
    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False

from .kinematic_adapter import KinematicFeatureAdapter
from .models_anomaly import MODEL_VERSION, KinematicTrajectoryTCN, TemporalAnomalyTCN

logger = logging.getLogger("anomaly_detector")

DEFAULT_MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
DEFAULT_ANOMALY_THRESHOLD = 0.60


@dataclass
class AnomalyResult:
    anomaly_score: float
    is_anomaly: bool
    confidence: float
    temporal_scores: List[float]
    peak_segment_index: int
    latency_ms: float
    model_version: str
    model_backend: str
    anomaly_category: str = "KINEMATIC_ANOMALY"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "anomaly_score": round(self.anomaly_score, 4),
            "is_anomaly": self.is_anomaly,
            "confidence": round(self.confidence, 4),
            "temporal_scores": [round(s, 4) for s in self.temporal_scores],
            "peak_segment_index": self.peak_segment_index,
            "latency_ms": round(self.latency_ms, 3),
            "model_version": self.model_version,
            "model_backend": self.model_backend,
            "anomaly_category": self.anomaly_category,
        }


class TemporalAnomalyDetector:
    """
    Inference interface for temporal anomaly detection models in Module 3.
    """

    def __init__(
        self,
        models_dir: Optional[Path | str] = None,
        use_onnx: bool = True,
        threshold: float = DEFAULT_ANOMALY_THRESHOLD,
    ):
        self.models_dir = Path(models_dir) if models_dir else DEFAULT_MODELS_DIR
        self.use_onnx = use_onnx and HAS_ORT
        self.threshold = threshold
        self.adapter = KinematicFeatureAdapter(sequence_length=32)

        self._kinematic_session: Optional[ort.InferenceSession] = None
        self._kinematic_torch: Optional[KinematicTrajectoryTCN] = None

        self._video_session: Optional[ort.InferenceSession] = None
        self._video_torch: Optional[TemporalAnomalyTCN] = None

        self._load_models()

    def _load_models(self) -> None:
        kinematic_onnx = self.models_dir / "kinematic_anomaly_tcn.onnx"
        kinematic_pt = self.models_dir / "best_kinematic_tcn.pt"

        if self.use_onnx and kinematic_onnx.exists():
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._kinematic_session = ort.InferenceSession(
                str(kinematic_onnx), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            logger.info("Loaded Kinematic Anomaly ONNX session: %s", kinematic_onnx.name)
        elif HAS_TORCH and kinematic_pt.exists():
            ckpt = torch.load(kinematic_pt, map_location="cpu")
            self._kinematic_torch = KinematicTrajectoryTCN(in_dim=12, hidden_dim=32)
            self._kinematic_torch.load_state_dict(ckpt["model_state"])
            self._kinematic_torch.eval()
            logger.info("Loaded Kinematic Anomaly PyTorch weights: %s", kinematic_pt.name)
        else:
            logger.warning("No pre-trained kinematic model found at %s. Inference will use fallback.", self.models_dir)

        # Video model
        video_onnx = self.models_dir / "anomaly_tcn.onnx"
        video_pt = self.models_dir / "best_video_anomaly_tcn.pt"

        if self.use_onnx and video_onnx.exists():
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._video_session = ort.InferenceSession(
                str(video_onnx), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            logger.info("Loaded Video Anomaly ONNX session: %s", video_onnx.name)
        elif HAS_TORCH and video_pt.exists():
            ckpt = torch.load(video_pt, map_location="cpu")
            in_dim = ckpt.get("in_dim", 1024)
            hidden_dim = ckpt.get("hidden_dim", 64)
            self._video_torch = TemporalAnomalyTCN(in_dim=in_dim, hidden_dim=hidden_dim)
            self._video_torch.load_state_dict(ckpt["model_state"])
            self._video_torch.eval()
            logger.info("Loaded Video Anomaly PyTorch weights: %s (in_dim=%d)", video_pt.name, in_dim)

    def score_kinematic_trajectory(
        self,
        trajectory_or_event: Union[Dict[str, Any], List[Dict[str, Any]]],
    ) -> AnomalyResult:
        """
        Calculates temporal anomaly score from Module 2 kinematic tracking data.

        Args:
          trajectory_or_event: UnitEvent dictionary or trajectory list.
        Returns:
          AnomalyResult with bag anomaly score, segment scores, and latency.
        """
        t0 = time.perf_counter()

        # Extract normalized (1, 32, 12) sequence
        if isinstance(trajectory_or_event, dict):
            seq = self.adapter.extract_from_unit_event(trajectory_or_event)
        elif isinstance(trajectory_or_event, list):
            seq = np.expand_dims(self.adapter.trajectory_to_sequence(trajectory_or_event), axis=0)
        else:
            seq = np.zeros((1, 32, 12), dtype=np.float32)

        # Run inference
        if self._kinematic_session is not None:
            backend = "onnxruntime"
            outputs = self._kinematic_session.run(None, {"temporal_sequence": seq})
            temporal_scores = outputs[0][0].tolist()
            bag_score = float(outputs[1][0, 0]) if outputs[1].ndim >= 2 else float(outputs[1][0])
        elif self._kinematic_torch is not None:
            backend = "pytorch"
            with torch.no_grad():
                t_in = torch.tensor(seq, dtype=torch.float32)
                t_scores, b_score = self._kinematic_torch(t_in)
                temporal_scores = t_scores[0].cpu().numpy().tolist()
                bag_score = float(b_score[0, 0].cpu().item())
        else:
            # Fallback heuristic if weights missing
            backend = "fallback"
            temporal_scores = [0.0] * 32
            bag_score = 0.0

        latency_ms = (time.perf_counter() - t0) * 1000.0
        peak_idx = int(np.argmax(temporal_scores))
        is_anom = bool(bag_score >= self.threshold)

        return AnomalyResult(
            anomaly_score=float(bag_score),
            is_anomaly=is_anom,
            confidence=float(max(bag_score, 1.0 - bag_score)),
            temporal_scores=[float(s) for s in temporal_scores],
            peak_segment_index=peak_idx,
            latency_ms=latency_ms,
            model_version=MODEL_VERSION,
            model_backend=backend,
            anomaly_category="KINEMATIC_BEHAVIORAL_ANOMALY",
        )

    def score_video_features(self, features: np.ndarray) -> AnomalyResult:
        """
        Calculates temporal anomaly score from video segment feature vectors (e.g. 1024-dim I3D).
        """
        t0 = time.perf_counter()

        feat = np.asarray(features, dtype=np.float32)
        if feat.ndim == 2:
            feat = np.expand_dims(feat, axis=0)  # (1, T, D)

        if self._video_session is not None:
            backend = "onnxruntime"
            outputs = self._video_session.run(None, {"temporal_sequence": feat})
            temporal_scores = outputs[0][0].tolist()
            bag_score = float(outputs[1][0, 0]) if outputs[1].ndim >= 2 else float(outputs[1][0])
        elif self._video_torch is not None:
            backend = "pytorch"
            with torch.no_grad():
                t_in = torch.tensor(feat, dtype=torch.float32)
                t_scores, b_score = self._video_torch(t_in)
                temporal_scores = t_scores[0].cpu().numpy().tolist()
                bag_score = float(b_score[0, 0].cpu().item())
        else:
            backend = "fallback"
            temporal_scores = [0.0] * feat.shape[1]
            bag_score = 0.0

        latency_ms = (time.perf_counter() - t0) * 1000.0
        peak_idx = int(np.argmax(temporal_scores))
        is_anom = bool(bag_score >= self.threshold)

        return AnomalyResult(
            anomaly_score=float(bag_score),
            is_anomaly=is_anom,
            confidence=float(max(bag_score, 1.0 - bag_score)),
            temporal_scores=[float(s) for s in temporal_scores],
            peak_segment_index=peak_idx,
            latency_ms=latency_ms,
            model_version=MODEL_VERSION,
            model_backend=backend,
            anomaly_category="VIDEO_TEMPORAL_ANOMALY",
        )


"""
PyTorch Reproduction of CVPR 2018 UCF-Crime Weakly Supervised Anomaly Detection Model.

Reference Publication:
  Waqas Sultani, Chen Chen, Mubarak Shah.
  "Real-world Anomaly Detection in Surveillance Videos."
  IEEE Conference on Computer Vision and Pattern Recognition (CVPR), 2018.

Source Repository:
  https://github.com/WaqasSultani/AnomalyDetectionCVPR2018

Architecture (Sequential MLP):
  - Layer 0 (dense_1): Dense(512, input_dim=4096, activation='relu', W_regularizer=l2(0.001))
  - Layer 1 (dropout_1): Dropout(p=0.6)
  - Layer 2 (dense_2): Dense(32, activation='linear', W_regularizer=l2(0.001))
  - Layer 3 (dropout_2): Dropout(p=0.6)
  - Layer 4 (dense_3): Dense(1, activation='sigmoid', W_regularizer=l2(0.001))

This file is isolated from Module 3 live production risk scoring.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import scipy.io
import torch
import torch.nn as nn

try:
    import onnxruntime as ort
    HAS_ORT = True
except ImportError:
    HAS_ORT = False

logger = logging.getLogger("cvpr2018_model")

MODEL_VERSION = "cvpr2018-ucf-crime-official-v1"
DEFAULT_WEIGHTS_PATH = Path(__file__).resolve().parent.parent / "models" / "weights_L1L2.mat"
DEFAULT_ONNX_PATH = Path(__file__).resolve().parent.parent / "models" / "cvpr2018_ucf_crime.onnx"


@dataclass
class CVPRAnomalyPrediction:
    """Standardized prediction output from the CVPR 2018 anomaly detector."""
    video_id: str
    bag_score: float
    is_anomaly: bool
    temporal_scores: List[float]
    peak_segment_index: int
    mean_score: float
    max_score: float
    min_score: float
    latency_ms: float
    backend: str
    model_version: str = MODEL_VERSION

    def to_dict(self) -> Dict[str, Any]:
        return {
            "video_id": self.video_id,
            "anomaly_score": round(self.bag_score, 4),
            "is_anomaly": self.is_anomaly,
            "mean_score": round(self.mean_score, 4),
            "max_score": round(self.max_score, 4),
            "min_score": round(self.min_score, 4),
            "peak_segment_index": self.peak_segment_index,
            "temporal_scores": [round(float(s), 4) for s in self.temporal_scores],
            "latency_ms": round(self.latency_ms, 3),
            "backend": self.backend,
            "model_version": self.model_version,
            "disclaimer": "Diagnostic CVPR 2018 benchmark reproduction score. Not a confirmed crime indicator.",
        }


class CVPR2018AnomalyModel(nn.Module):
    """
    Faithful PyTorch reproduction of Sultani et al. CVPR 2018 sequential anomaly MLP.
    Maps 4096-dimensional C3D feature vectors to temporal segment anomaly scores in [0.0, 1.0].
    """

    def __init__(self, in_dim: int = 4096, top_k: int = 3, dropout: float = 0.6):
        super().__init__()
        self.in_dim = in_dim
        self.top_k = top_k
        self.model_version = MODEL_VERSION

        # Layer 0: Dense(512) + ReLU
        self.fc1 = nn.Linear(in_dim, 512, bias=True)
        self.relu = nn.ReLU()
        self.dropout1 = nn.Dropout(p=dropout)

        # Layer 2: Dense(32) + Linear (no activation, as verified in model.json)
        self.fc2 = nn.Linear(512, 32, bias=True)
        self.dropout2 = nn.Dropout(p=dropout)

        # Layer 4: Dense(1) + Sigmoid
        self.fc3 = nn.Linear(32, 1, bias=True)
        self.sigmoid = nn.Sigmoid()

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Forward pass.
        Args:
            x: Input tensor of shape (batch_size, seq_len, in_dim) or (seq_len, in_dim)
        Returns:
            temporal_scores: Shape (batch_size, seq_len) in range [0, 1]
            bag_score: Shape (batch_size, 1) in range [0, 1]
        """
        if x.dim() == 2:
            x = x.unsqueeze(0)  # (1, seq_len, in_dim)

        if x.size(-1) != self.in_dim:
            raise ValueError(
                f"Expected feature dimension {self.in_dim}, but received {x.size(-1)}. "
                "CVPR 2018 model requires 4096-dimensional C3D segment embeddings."
            )

        # Layer 0: FC(4096 -> 512) -> ReLU -> Dropout
        h1 = self.relu(self.fc1(x))
        h1 = self.dropout1(h1)

        # Layer 2: FC(512 -> 32) -> Linear (Identity) -> Dropout
        h2 = self.fc2(h1)
        h2 = self.dropout2(h2)

        # Layer 4: FC(32 -> 1) -> Sigmoid
        logits = self.fc3(h2)
        temporal_scores = self.sigmoid(logits).squeeze(-1)  # (batch_size, seq_len)

        # Bag score: Top-k segment average (Multiple Instance Learning protocol)
        if temporal_scores.size(1) >= self.top_k:
            topk_scores, _ = torch.topk(temporal_scores, self.top_k, dim=1)
            bag_score = torch.mean(topk_scores, dim=1, keepdim=True)
        else:
            bag_score = torch.mean(temporal_scores, dim=1, keepdim=True)

        return temporal_scores, bag_score

    def count_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)


def load_official_cvpr2018_weights(
    model: CVPR2018AnomalyModel,
    weights_path: Union[str, Path] = DEFAULT_WEIGHTS_PATH,
) -> CVPR2018AnomalyModel:
    """
    Loads official pretrained weights from weights_L1L2.mat into PyTorch model.
    Performs zero-approximation transposition from Keras (in, out) to PyTorch (out, in).
    """
    w_path = Path(weights_path)
    if not w_path.exists():
        raise FileNotFoundError(f"CVPR 2018 weights file not found at: {w_path.resolve()}")

    mat = scipy.io.loadmat(str(w_path))

    # Validate presence of expected keys
    for k in ["0", "2", "4"]:
        if k not in mat:
            raise KeyError(f"Expected layer key '{k}' in mat file, but found: {list(mat.keys())}")

    # Layer 0: Dense(512, 4096)
    w0 = mat["0"][0, 0]  # Shape in Keras: (4096, 512)
    b0 = mat["0"][0, 1].flatten()  # Shape in Keras: (512,)
    if w0.shape != (4096, 512) or b0.shape != (512,):
        raise ValueError(f"Unexpected Layer 0 shapes: W={w0.shape}, b={b0.shape}. Expected (4096, 512) and (512,).")

    # Layer 2: Dense(32, 512)
    w2 = mat["2"][0, 0]  # Shape in Keras: (512, 32)
    b2 = mat["2"][0, 1].flatten()  # Shape in Keras: (32,)
    if w2.shape != (512, 32) or b2.shape != (32,):
        raise ValueError(f"Unexpected Layer 2 shapes: W={w2.shape}, b={b2.shape}. Expected (512, 32) and (32,).")

    # Layer 4: Dense(1, 32)
    w4 = mat["4"][0, 0]  # Shape in Keras: (32, 1)
    b4 = mat["4"][0, 1].flatten()  # Shape in Keras: (1,)
    if w4.shape != (32, 1) or b4.shape != (1,):
        raise ValueError(f"Unexpected Layer 4 shapes: W={w4.shape}, b={b4.shape}. Expected (32, 1) and (1,).")

    # Transpose Keras (in, out) -> PyTorch (out, in) without approximation
    with torch.no_grad():
        model.fc1.weight.copy_(torch.from_numpy(w0.T).float())
        model.fc1.bias.copy_(torch.from_numpy(b0).float())

        model.fc2.weight.copy_(torch.from_numpy(w2.T).float())
        model.fc2.bias.copy_(torch.from_numpy(b2).float())

        model.fc3.weight.copy_(torch.from_numpy(w4.T).float())
        model.fc3.bias.copy_(torch.from_numpy(b4).float())

    model.eval()
    logger.info("Successfully loaded official CVPR 2018 weights from %s", w_path.name)
    return model


class CVPR2018InferenceEngine:
    """
    Deterministic inference runner for the CVPR 2018 anomaly detector.
    Supports both PyTorch and ONNX Runtime execution backends.
    """

    def __init__(
        self,
        weights_path: Optional[Union[str, Path]] = None,
        onnx_path: Optional[Union[str, Path]] = None,
        use_onnx: bool = True,
        threshold: float = 0.50,
    ):
        self.weights_path = Path(weights_path) if weights_path else DEFAULT_WEIGHTS_PATH
        self.onnx_path = Path(onnx_path) if onnx_path else DEFAULT_ONNX_PATH
        self.threshold = threshold
        self.use_onnx = use_onnx and HAS_ORT and self.onnx_path.exists()

        self._model_torch: Optional[CVPR2018AnomalyModel] = None
        self._session_onnx: Optional[ort.InferenceSession] = None

        if self.use_onnx:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._session_onnx = ort.InferenceSession(
                str(self.onnx_path), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            logger.info("Loaded CVPR 2018 ONNX Runtime session: %s", self.onnx_path.name)
        else:
            self._model_torch = CVPR2018AnomalyModel(in_dim=4096, top_k=3)
            load_official_cvpr2018_weights(self._model_torch, self.weights_path)
            self._model_torch.eval()
            logger.info("Loaded CVPR 2018 PyTorch model: %s", self.weights_path.name)

    def score_video_features(
        self,
        features: Union[np.ndarray, torch.Tensor],
        video_id: str = "unknown_video",
    ) -> CVPRAnomalyPrediction:
        """
        Runs inference on 32-segment feature array (shape: (32, 4096) or (1, 32, 4096)).
        """
        t0 = time.perf_counter()

        if isinstance(features, torch.Tensor):
            feat_np = features.detach().cpu().numpy()
        else:
            feat_np = np.asarray(features, dtype=np.float32)

        if np.isnan(feat_np).any() or np.isinf(feat_np).any():
            raise ValueError(f"Input features for {video_id} contain NaN or Inf values.")

        if feat_np.ndim == 2:
            feat_np = np.expand_dims(feat_np, axis=0)  # (1, 32, 4096)

        if feat_np.shape[-1] != 4096:
            raise ValueError(
                f"Feature vector dimension {feat_np.shape[-1]} is invalid. Expected 4096."
            )

        if self._session_onnx is not None:
            backend = "onnxruntime"
            outputs = self._session_onnx.run(None, {"temporal_sequence": feat_np.astype(np.float32)})
            temporal_scores = outputs[0][0].tolist()
            bag_score = float(outputs[1][0, 0]) if outputs[1].ndim >= 2 else float(outputs[1][0])
        elif self._model_torch is not None:
            backend = "pytorch"
            with torch.no_grad():
                inp_t = torch.from_numpy(feat_np).float()
                t_scores, b_score = self._model_torch(inp_t)
            temporal_scores = t_scores[0].tolist()
            bag_score = float(b_score[0, 0].item())
        else:
            raise RuntimeError("Neither PyTorch nor ONNX engine is initialized.")

        latency_ms = (time.perf_counter() - t0) * 1000.0
        scores_arr = np.array(temporal_scores)
        peak_idx = int(np.argmax(scores_arr))

        return CVPRAnomalyPrediction(
            video_id=video_id,
            bag_score=bag_score,
            is_anomaly=bool(bag_score >= self.threshold),
            temporal_scores=temporal_scores,
            peak_segment_index=peak_idx,
            mean_score=float(np.mean(scores_arr)),
            max_score=float(np.max(scores_arr)),
            min_score=float(np.min(scores_arr)),
            latency_ms=latency_ms,
            backend=backend,
        )

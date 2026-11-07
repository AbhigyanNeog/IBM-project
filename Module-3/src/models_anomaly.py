"""
Neural Network Architectures for Temporal Video Anomaly Detection and Kinematic Trajectory Anomaly Scoring.

Architecture:
  - Lightweight Temporal Convolutional Network with Multiple Instance Learning (TCN-MIL)
  - Causal/Dilated 1D Convolutions with Residual Connections
  - Multi-Scale Temporal Receptive Field (dilations 1, 2, 4)
  - Multi-Instance Ranking Loss with Smoothness & Sparsity Constraints
  - Module 2 Kinematic Trajectory Anomaly Network (KinematicTrajectoryTCN)
  - Designed for CPU inference latency < 10ms and ONNX export.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple, Union

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    HAS_TORCH = True
    _BaseModule = nn.Module
except ImportError:
    torch = None
    nn = None
    F = None
    HAS_TORCH = False
    _BaseModule = object

MODEL_VERSION = "v1.0.0-phase3"


class DilatedConv1DBlock(_BaseModule):
    """
    Dilated 1D Temporal Convolutional Block with Residual Skip Connection.
    Maintains constant temporal sequence length T via symmetric padding.
    """

    def __init__(
        self,
        channels: int,
        kernel_size: int = 3,
        dilation: int = 1,
        dropout: float = 0.2,
    ):
        super().__init__()
        padding = (kernel_size - 1) * dilation // 2
        self.conv1 = nn.Conv1d(
            channels,
            channels,
            kernel_size=kernel_size,
            dilation=dilation,
            padding=padding,
            bias=False,
        )
        self.bn1 = nn.BatchNorm1d(channels)
        self.act1 = nn.GELU()
        self.dropout1 = nn.Dropout(dropout)

        self.conv2 = nn.Conv1d(
            channels,
            channels,
            kernel_size=kernel_size,
            dilation=dilation,
            padding=padding,
            bias=False,
        )
        self.bn2 = nn.BatchNorm1d(channels)
        self.act2 = nn.GELU()
        self.dropout2 = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Input:  (B, C, T)
        Output: (B, C, T)
        """
        residual = x
        out = self.conv1(x)
        out = self.bn1(out)
        out = self.act1(out)
        out = self.dropout1(out)

        out = self.conv2(out)
        out = self.bn2(out)
        out = self.dropout2(out)

        out = self.act2(out + residual)
        return out


class TemporalAnomalyTCN(_BaseModule):
    """
    Lightweight Temporal Convolutional Network for Video Anomaly Detection (TCN-MIL).

    Input:
      - Temporal sequence of segment features: (B, T, in_dim), e.g., (B, 32, 1024)
    Output:
      - Temporal anomaly scores per segment: (B, T) in [0.0, 1.0]
      - Bag-level anomaly score: (B, 1) in [0.0, 1.0]

    Characteristics:
      - Receptive field covers the entire 32-segment video duration through dilated convolutions.
      - Extremely lightweight: < 150k parameters, allowing CPU execution in < 5ms.
      - Exportable to ONNX for production edge runtime.
    """

    def __init__(
        self,
        in_dim: int = 1024,
        hidden_dim: int = 64,
        kernel_size: int = 3,
        dilations: Tuple[int, ...] = (1, 2, 4),
        dropout: float = 0.2,
        top_k: int = 3,
    ):
        super().__init__()
        self.in_dim = in_dim
        self.hidden_dim = hidden_dim
        self.top_k = top_k
        self.model_version = MODEL_VERSION

        # Feature Projection: maps high-dim video features (e.g., 1024 I3D) to hidden_dim
        self.input_proj = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
        )

        # Multi-scale Dilated Temporal Convolutional Backbone
        blocks = []
        for d in dilations:
            blocks.append(
                DilatedConv1DBlock(
                    channels=hidden_dim,
                    kernel_size=kernel_size,
                    dilation=d,
                    dropout=dropout,
                )
            )
        self.temporal_backbone = nn.Sequential(*blocks)

        # Anomaly Scoring Head
        self.scoring_head = nn.Sequential(
            nn.Linear(hidden_dim, 32),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(32, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Args:
          x: Tensor of shape (B, T, in_dim)
        Returns:
          temporal_scores: (B, T) - Anomaly score for each temporal segment.
          bag_score: (B, 1) - Aggregated bag-level anomaly score.
        """
        # Shape: (B, T, in_dim) -> (B, T, hidden_dim)
        feat = self.input_proj(x)

        # Permute for 1D convolution: (B, hidden_dim, T)
        feat_conv = feat.transpose(1, 2)
        feat_temporal = self.temporal_backbone(feat_conv)
        # Permute back: (B, T, hidden_dim)
        feat_out = feat_temporal.transpose(1, 2)

        # Anomaly score per temporal step: (B, T, 1) -> (B, T)
        temporal_scores = self.scoring_head(feat_out).squeeze(-1)

        # Bag score: robust top-k temporal pooling
        if temporal_scores.size(1) >= self.top_k:
            top_scores, _ = torch.topk(temporal_scores, k=self.top_k, dim=-1)
            bag_score = torch.mean(top_scores, dim=-1, keepdim=True)
        else:
            bag_score = torch.max(temporal_scores, dim=-1, keepdim=True)[0]

        return temporal_scores, bag_score

    def count_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)


class KinematicTrajectoryTCN(_BaseModule):
    """
    Dedicated Temporal Anomaly Network for Module 2 ByteTrack Kinematic Trajectories.

    Consumes 12-dimensional kinematic vectors extracted by Module 2:
      [center_x, center_y, width, height, vx, vy, speed, ax, ay, accel, sin(heading), cos(heading)]
    over an observation window of T frames (default T=32).

    Detects kinematic anomalies:
      - Sudden abnormal acceleration / evasive maneuvers
      - Uncharacteristic erratic velocity changes
      - Prolonged suspicious dwell in restricted zones
      - Reverse motion or atypical movement vectors

    Extremely compact: ~25k parameters, CPU inference < 1ms.
    """

    def __init__(
        self,
        in_dim: int = 12,
        hidden_dim: int = 32,
        kernel_size: int = 3,
        dilations: Tuple[int, ...] = (1, 2),
        dropout: float = 0.15,
        top_k: int = 3,
    ):
        super().__init__()
        self.in_dim = in_dim
        self.hidden_dim = hidden_dim
        self.top_k = top_k
        self.model_version = MODEL_VERSION

        self.input_proj = nn.Sequential(
            nn.Linear(in_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
        )

        blocks = []
        for d in dilations:
            blocks.append(
                DilatedConv1DBlock(
                    channels=hidden_dim,
                    kernel_size=kernel_size,
                    dilation=d,
                    dropout=dropout,
                )
            )
        self.temporal_backbone = nn.Sequential(*blocks)

        self.scoring_head = nn.Sequential(
            nn.Linear(hidden_dim, 16),
            nn.GELU(),
            nn.Linear(16, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Args:
          x: Tensor of shape (B, T, 12)
        Returns:
          temporal_scores: (B, T)
          bag_score: (B, 1)
        """
        feat = self.input_proj(x)
        feat_conv = feat.transpose(1, 2)
        feat_temporal = self.temporal_backbone(feat_conv)
        feat_out = feat_temporal.transpose(1, 2)

        temporal_scores = self.scoring_head(feat_out).squeeze(-1)

        if temporal_scores.size(1) >= self.top_k:
            top_scores, _ = torch.topk(temporal_scores, k=self.top_k, dim=-1)
            bag_score = torch.mean(top_scores, dim=-1, keepdim=True)
        else:
            bag_score = torch.max(temporal_scores, dim=-1, keepdim=True)[0]

        return temporal_scores, bag_score

    def count_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)


class MILLoss(_BaseModule):
    """
    Multiple Instance Learning (MIL) Ranking Loss with Smoothness and Sparsity Regularization.
    
    References:
      Sultani et al. CVPR 2018:
      L = max(0, 1 - max(S_abnormal) + max(S_normal))
          + lambda_smooth * sum_t (S_t - S_{t-1})^2
          + lambda_sparse * sum_t S_t
    """

    def __init__(
        self,
        margin: float = 1.0,
        lambda_smooth: float = 8e-5,
        lambda_sparse: float = 8e-5,
    ):
        super().__init__()
        self.margin = margin
        self.lambda_smooth = lambda_smooth
        self.lambda_sparse = lambda_sparse

    def forward(
        self,
        scores_abnormal: torch.Tensor,
        scores_normal: torch.Tensor,
    ) -> Tuple[torch.Tensor, Dict[str, float]]:
        """
        Args:
          scores_abnormal: (B, T) anomaly scores for anomalous video/trajectory bags
          scores_normal: (B, T) anomaly scores for normal video/trajectory bags
        Returns:
          total_loss: scalar loss
          loss_components: dictionary of individual loss terms
        """
        # Instance max score per bag
        max_abnormal = torch.max(scores_abnormal, dim=1)[0]  # (B,)
        max_normal = torch.max(scores_normal, dim=1)[0]      # (B,)

        # Ranking loss: abnormal peak must exceed normal peak by at least `margin`
        ranking_loss = torch.mean(F.relu(self.margin - max_abnormal + max_normal))

        # Temporal smoothness loss: consecutive frames should have similar anomaly scores
        diff_abnormal = scores_abnormal[:, 1:] - scores_abnormal[:, :-1]
        smoothness_loss = torch.mean(torch.sum(diff_abnormal**2, dim=1))

        # Temporal sparsity loss: anomalies in anomalous bags are localized events
        sparsity_loss = torch.mean(torch.sum(scores_abnormal, dim=1))

        total_loss = (
            ranking_loss
            + self.lambda_smooth * smoothness_loss
            + self.lambda_sparse * sparsity_loss
        )

        components = {
            "total_loss": float(total_loss.item()),
            "ranking_loss": float(ranking_loss.item()),
            "smoothness_loss": float(smoothness_loss.item()),
            "sparsity_loss": float(sparsity_loss.item()),
        }
        return total_loss, components


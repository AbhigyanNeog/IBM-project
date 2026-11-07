"""
Kinematic Feature Adaptation Layer for Module 2 -> Module 3 Anomaly Detection.

This module bridges Module 2's ByteTrack kinematic feature outputs:
  - Bounding box & center coordinates
  - Velocity vector (vx, vy, magnitude)
  - Acceleration vector (ax, ay, magnitude)
  - Movement direction / heading angle
  - Track duration & dwell time
  - Timestamped trajectory history

into continuous, normalized, fixed-length temporal feature sequences of shape
(T=32, D=12) required by the temporal anomaly detection models.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

# Feature vector dimensionality
KINEMATIC_FEATURE_DIM = 12
DEFAULT_WINDOW_LENGTH = 32

# Typical physical normalization bounds for surveillance cameras
MAX_NORMALIZED_SPEED = 2.0      # In normalized units / second
MAX_NORMALIZED_ACCEL = 5.0      # In normalized units / second^2


class KinematicFeatureAdapter:
    """
    Transforms raw and historical tracking kinematics from Module 2 UnitEvents
    into normalized feature tensors ready for temporal sequence models.
    """

    def __init__(self, sequence_length: int = DEFAULT_WINDOW_LENGTH):
        self.sequence_length = sequence_length

    @staticmethod
    def extract_point_vector(point: Dict[str, Any]) -> np.ndarray:
        """
        Extracts a single 12-dimensional feature vector from a trajectory point.

        Feature Vector Layout (12 dimensions):
          [0]: center_x (0.0 to 1.0)
          [1]: center_y (0.0 to 1.0)
          [2]: bbox_w (0.0 to 1.0)
          [3]: bbox_h (0.0 to 1.0)
          [4]: vx_norm (-1.0 to 1.0, clamped)
          [5]: vy_norm (-1.0 to 1.0, clamped)
          [6]: speed_norm (0.0 to 1.0, clamped)
          [7]: ax_norm (-1.0 to 1.0, clamped)
          [8]: ay_norm (-1.0 to 1.0, clamped)
          [9]: accel_norm (0.0 to 1.0, clamped)
          [10]: sin(heading) (-1.0 to 1.0)
          [11]: cos(heading) (-1.0 to 1.0)
        """
        # Center coordinates
        cx = float(point.get("center_x", 0.5))
        cy = float(point.get("center_y", 0.5))

        # Bounding box
        bbox = point.get("bbox", {})
        if isinstance(bbox, dict):
            w = float(bbox.get("width", 0.1))
            h = float(bbox.get("height", 0.1))
        elif isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
            # Format: [x, y, w, h] or [x1, y1, x2, y2]
            w = float(bbox[2])
            h = float(bbox[3])
        else:
            w = 0.1
            h = 0.1

        # Velocity
        vx = float(point.get("vx", 0.0))
        vy = float(point.get("vy", 0.0))
        speed = float(point.get("speed", point.get("velocity", math.hypot(vx, vy))))

        # Clamped & normalized velocity
        vx_norm = float(np.clip(vx / MAX_NORMALIZED_SPEED, -1.0, 1.0))
        vy_norm = float(np.clip(vy / MAX_NORMALIZED_SPEED, -1.0, 1.0))
        speed_norm = float(np.clip(speed / MAX_NORMALIZED_SPEED, 0.0, 1.0))

        # Acceleration
        ax = float(point.get("ax", 0.0))
        ay = float(point.get("ay", 0.0))
        accel = float(point.get("accel", point.get("acceleration_mag", math.hypot(ax, ay))))

        ax_norm = float(np.clip(ax / MAX_NORMALIZED_ACCEL, -1.0, 1.0))
        ay_norm = float(np.clip(ay / MAX_NORMALIZED_ACCEL, -1.0, 1.0))
        accel_norm = float(np.clip(accel / MAX_NORMALIZED_ACCEL, 0.0, 1.0))

        # Heading direction
        direction_deg = float(point.get("direction", 0.0))
        rad = math.radians(direction_deg)
        sin_dir = math.sin(rad)
        cos_dir = math.cos(rad)

        return np.array(
            [
                np.clip(cx, 0.0, 1.0),
                np.clip(cy, 0.0, 1.0),
                np.clip(w, 0.0, 1.0),
                np.clip(h, 0.0, 1.0),
                vx_norm,
                vy_norm,
                speed_norm,
                ax_norm,
                ay_norm,
                accel_norm,
                sin_dir,
                cos_dir,
            ],
            dtype=np.float32,
        )

    def trajectory_to_sequence(
        self,
        trajectory: List[Dict[str, Any]],
        current_kinematics: Optional[Dict[str, Any]] = None,
    ) -> np.ndarray:
        """
        Converts a trajectory list into a fixed-length sequence (T=sequence_length, 12).
        If history has fewer than T points, prepends the earliest point (causal historical hold).
        If history has more than T points, takes the most recent T points.
        """
        points = list(trajectory)
        if current_kinematics is not None and (not points or points[-1] != current_kinematics):
            points.append(current_kinematics)

        if not points:
            # Default zero sequence
            return np.zeros((self.sequence_length, KINEMATIC_FEATURE_DIM), dtype=np.float32)

        # Convert each point to 12-dim vector
        raw_vectors = [self.extract_point_vector(p) for p in points]
        arr = np.stack(raw_vectors, axis=0)  # (N, 12)

        n_pts = arr.shape[0]
        if n_pts >= self.sequence_length:
            # Slice most recent T points
            return arr[-self.sequence_length :].astype(np.float32)
        else:
            # Pad earliest point causal replication
            pad_count = self.sequence_length - n_pts
            first_vector = arr[0:1, :]
            pad_block = np.repeat(first_vector, pad_count, axis=0)
            return np.vstack([pad_block, arr]).astype(np.float32)

    def extract_from_unit_event(self, event_dict: Dict[str, Any]) -> np.ndarray:
        """
        Extracts kinematic temporal sequence from a Module 2 UnitEvent or raw dictionary.
        Supports:
          1. Full Envelope format: {"payload": {...}}
          2. Standard UnitEventPayload: {"track_history": [...], "position": {...}, ...}
          3. Legacy / Attributes format: {"attributes": {"kinematics": {"trajectory": [...]}}}
        """
        # Unwrap envelope if present
        target_dict = event_dict.get("payload", event_dict) if isinstance(event_dict, dict) else {}
        if not isinstance(target_dict, dict):
            target_dict = {}

        attrs = target_dict.get("attributes", {})
        kinematics = attrs.get("kinematics") if isinstance(attrs, dict) else None

        trajectory = []
        if isinstance(kinematics, dict) and "trajectory" in kinematics:
            trajectory = kinematics["trajectory"]
        elif isinstance(attrs, dict) and "trajectory" in attrs:
            trajectory = attrs["trajectory"]
        elif "track_history" in target_dict and isinstance(target_dict["track_history"], list):
            trajectory = target_dict["track_history"]

        curr_pt = None
        if isinstance(kinematics, dict):
            curr_pt = {
                "center_x": kinematics.get("center", {}).get("x", 0.5),
                "center_y": kinematics.get("center", {}).get("y", 0.5),
                "bbox": kinematics.get("bbox", {}),
                "vx": kinematics.get("velocity", {}).get("x", 0.0),
                "vy": kinematics.get("velocity", {}).get("y", 0.0),
                "speed": kinematics.get("velocity", {}).get("magnitude", 0.0),
                "ax": kinematics.get("acceleration", {}).get("x", 0.0),
                "ay": kinematics.get("acceleration", {}).get("y", 0.0),
                "accel": kinematics.get("acceleration", {}).get("magnitude", 0.0),
                "direction": kinematics.get("direction", {}).get("degrees", 0.0),
            }
        elif "position" in target_dict:
            pos = target_dict.get("position", {}) or {}
            reg = target_dict.get("region", {}) or {}
            vel = float(target_dict.get("velocity", 0.0) or 0.0)
            dir_deg = float(target_dict.get("direction", 0.0) or 0.0)
            rad = math.radians(dir_deg)
            curr_pt = {
                "center_x": pos.get("center_x", 0.5),
                "center_y": pos.get("center_y", 0.5),
                "bbox": reg,
                "vx": vel * math.cos(rad),
                "vy": vel * math.sin(rad),
                "speed": vel,
                "ax": 0.0,
                "ay": 0.0,
                "accel": 0.0,
                "direction": dir_deg,
            }

        seq = self.trajectory_to_sequence(trajectory, current_kinematics=curr_pt)
        # Return batch-ready shape (1, T, 12)
        return np.expand_dims(seq, axis=0)


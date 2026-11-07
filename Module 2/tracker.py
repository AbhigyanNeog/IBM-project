"""
Minimal IOU-based tracker for Module 2.

This is a deliberately simple baseline so you have zero extra dependencies
to get a Day-15 demo working. Swap in ByteTrack (e.g. via the `supervision`
package) later once you need better identity persistence under occlusion --
the UnitAIService interface below doesn't change either way.

Track IDs are namespaced with the source_id and a restart counter loaded
from disk, so a process restart never reuses an identifier that was already
published (a required test in the spec).
"""

from __future__ import annotations

import json
import math
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from detector import Detection

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "data" / "tracker_state"


def parse_iso_or_epoch(ts: Optional[Union[str, float, int]]) -> Optional[float]:
    """
    Parses an ISO-8601 UTC string (e.g. '2026-11-04T12:00:00.123Z')
    or numeric timestamp into epoch seconds (float).
    """
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        return float(ts)
    if isinstance(ts, str):
        cleaned = ts.strip()
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            return dt.timestamp()
        except Exception:
            return None
    return None


@dataclass
class Track:
    track_id: str
    class_name: str
    x: float
    y: float
    width: float
    height: float
    misses: int = 0
    hits: int = 1


@dataclass
class TrackedObject:
    """Rich track record containing kinematics, trajectory history, and state."""
    track_id: str
    class_name: str
    confidence: float
    x: float
    y: float
    width: float
    height: float
    center_x: float
    center_y: float
    source_id: str = "camera-default"
    misses: int = 0
    hits: int = 1
    history: List[dict] = field(default_factory=list)

    # Kinematics
    velocity: float = 0.0          # Normalized coordinate speed (magnitude)
    velocity_mag: float = 0.0      # Velocity magnitude in norm_units_per_sec (or per-frame if no dt)
    vx: float = 0.0                # Horizontal velocity (+x = right)
    vy: float = 0.0                # Vertical velocity (+y = down in image coords)
    acceleration_mag: float = 0.0  # Acceleration magnitude in norm_units_per_sec2
    ax: float = 0.0                # Horizontal acceleration
    ay: float = 0.0                # Vertical acceleration
    direction: float = 0.0         # Heading angle in degrees [0.0, 360.0), 0 = East, 90 = North

    # Temporal & Dwell tracking
    first_timestamp: Optional[str] = None
    last_timestamp: Optional[str] = None
    first_epoch: Optional[float] = None
    last_epoch: Optional[float] = None
    duration_seconds: float = 0.0
    dwell_seconds: float = 0.0
    dwell_anchor_x: float = 0.0
    dwell_anchor_y: float = 0.0
    dwell_start_epoch: Optional[float] = None
    is_stationary: bool = True

    detection: Optional[Detection] = None

    def get_kinematics_dict(self) -> dict:
        """Structured dictionary conforming to Module 2 / Module 3 kinematics specification."""
        return {
            "track_id": self.track_id,
            "source_id": self.source_id,
            "timestamp": self.last_timestamp,
            "epoch": self.last_epoch,
            "bbox": {
                "x": round(self.x, 4),
                "y": round(self.y, 4),
                "width": round(self.width, 4),
                "height": round(self.height, 4),
            },
            "center": {
                "x": round(self.center_x, 4),
                "y": round(self.center_y, 4),
            },
            "velocity": {
                "x": round(self.vx, 4),
                "y": round(self.vy, 4),
                "magnitude": round(self.velocity_mag, 4),
                "unit": "norm_units_per_sec",
            },
            "acceleration": {
                "x": round(self.ax, 4),
                "y": round(self.ay, 4),
                "magnitude": round(self.acceleration_mag, 4),
                "unit": "norm_units_per_sec2",
            },
            "direction": {
                "degrees": round(self.direction, 2),
                "convention": "0_deg_east_90_deg_north",
            },
            "temporal": {
                "hits": self.hits,
                "duration_seconds": round(self.duration_seconds, 3),
                "dwell_seconds": round(self.dwell_seconds, 3),
                "is_stationary": self.is_stationary,
            },
            "trajectory": list(self.history),
        }

    def to_dict(self) -> dict:
        return {
            "track_id": self.track_id,
            "source_id": self.source_id,
            "class_name": self.class_name,
            "confidence": round(self.confidence, 4),
            "bbox": {
                "x": round(self.x, 4),
                "y": round(self.y, 4),
                "width": round(self.width, 4),
                "height": round(self.height, 4),
            },
            "position": {
                "center_x": round(self.center_x, 4),
                "center_y": round(self.center_y, 4),
            },
            "hits": self.hits,
            "misses": self.misses,
            "velocity": round(self.velocity_mag, 4),
            "direction": round(self.direction, 2),
            "vx": round(self.vx, 4),
            "vy": round(self.vy, 4),
            "ax": round(self.ax, 4),
            "ay": round(self.ay, 4),
            "acceleration_mag": round(self.acceleration_mag, 4),
            "duration_seconds": round(self.duration_seconds, 3),
            "dwell_seconds": round(self.dwell_seconds, 3),
            "is_stationary": self.is_stationary,
            "history_length": len(self.history),
        }


def _iou(a: Detection, b: Track | TrackedObject) -> float:
    ax1, ay1, ax2, ay2 = a.x, a.y, a.x + a.width, a.y + a.height
    bx1, by1, bx2, by2 = b.x, b.y, b.x + b.width, b.y + b.height

    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = a.width * a.height
    area_b = b.width * b.height
    return inter / (area_a + area_b - inter)


def _similarity(det: Detection, tr: Track | TrackedObject, distance_weight: float = 0.8) -> float:
    """Computes similarity combining IOU with center proximity fallback."""
    iou_score = _iou(det, tr)
    det_cx = det.x + det.width / 2.0
    det_cy = det.y + det.height / 2.0
    tr_cx = tr.center_x if isinstance(tr, TrackedObject) else (tr.x + tr.width / 2.0)
    tr_cy = tr.center_y if isinstance(tr, TrackedObject) else (tr.y + tr.height / 2.0)
    dist = math.hypot(det_cx - tr_cx, det_cy - tr_cy)

    prox_score = max(0.0, 1.0 - (dist / 0.35)) * distance_weight if dist < 0.35 else 0.0
    return max(iou_score, prox_score)


class ByteTracker:
    """
    ByteTrack-style Multi-Object Tracker.
    
    Key Features:
    1. Two-stage IOU matching: matches high-confidence detections first, then
       recovers occluded/blurred low-confidence detections against remaining tracks.
    2. Short-term trajectory history (last N positions).
    3. Direction and velocity estimation from temporal displacements.
    4. Handles temporary detection loss (grace period of max_misses frames).
    5. Restart-safe track ID namespacing persisted to disk.
    """

    def __init__(
        self,
        source_id: str,
        high_thresh: float = 0.4,
        low_thresh: float = 0.1,
        match_thresh: float = 0.3,
        max_misses: int = 15,
        max_history: int = 30,
        state_dir: Optional[Path | str] = None,
    ):
        self.source_id = source_id
        self.high_thresh = high_thresh
        self.low_thresh = low_thresh
        self.match_thresh = match_thresh
        self.max_misses = max_misses
        self.max_history = max_history

        self.state_dir = Path(state_dir) if state_dir else DEFAULT_STATE_DIR
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._restart_file = self.state_dir / f"{source_id}.restart_count"
        self._restart_count = self._load_and_bump_restart_count()

        self.tracked_objects: List[TrackedObject] = []
        self._next_id_int = 1
        self.tracks_created_total: int = 0
        self.tracks_recovered_total: int = 0
        self.tracks_lost_total: int = 0

    def _load_and_bump_restart_count(self) -> int:
        count = 0
        if self._restart_file.exists():
            try:
                count = int(self._restart_file.read_text().strip() or 0)
            except Exception:
                count = 0
        count += 1
        self._restart_file.write_text(str(count))
        return count

    def _new_track_id(self) -> str:
        tid = f"{self.source_id}-r{self._restart_count}-{self._next_id_int:04d}-{uuid.uuid4().hex[:4]}"
        self._next_id_int += 1
        return tid

    def update(
        self,
        detections: List[Detection],
        frame_idx: int = 0,
        timestamp: Optional[str] = None
    ) -> List[TrackedObject]:
        """
        Executes two-stage ByteTrack matching and returns currently active tracked objects.
        """
        # Separate detections into high-conf and low-conf
        dets_high: List[Detection] = []
        dets_low: List[Detection] = []
        for d in detections:
            if d.confidence >= self.high_thresh:
                dets_high.append(d)
            elif d.confidence >= self.low_thresh:
                dets_low.append(d)

        # Stage 1: Match high confidence detections with active tracks
        matched_tracks_stage1: set[int] = set()
        matched_dets_stage1: set[int] = set()
        assigned_results: List[TrackedObject] = []

        for d_idx, det in enumerate(dets_high):
            best_iou, best_t_idx = 0.0, -1
            for t_idx, tr in enumerate(self.tracked_objects):
                if t_idx in matched_tracks_stage1 or tr.class_name != det.class_name:
                    continue
                score = _similarity(det, tr)
                if score > best_iou:
                    best_iou, best_t_idx = score, t_idx

            if best_t_idx >= 0 and best_iou >= self.match_thresh:
                tr = self.tracked_objects[best_t_idx]
                self._update_track_state(tr, det, frame_idx, timestamp)
                matched_tracks_stage1.add(best_t_idx)
                matched_dets_stage1.add(d_idx)
                assigned_results.append(tr)

        # Stage 2: Match remaining tracks with low confidence detections (recovering lost/occluded objects)
        unmatched_track_indices = [
            i for i in range(len(self.tracked_objects)) if i not in matched_tracks_stage1
        ]
        matched_tracks_stage2: set[int] = set()

        for d_idx, det in enumerate(dets_low):
            best_iou, best_t_idx = 0.0, -1
            for t_idx in unmatched_track_indices:
                if t_idx in matched_tracks_stage2:
                    continue
                tr = self.tracked_objects[t_idx]
                if tr.class_name != det.class_name:
                    continue
                score = _similarity(det, tr)
                if score > best_iou:
                    best_iou, best_t_idx = score, t_idx

            if best_t_idx >= 0 and best_iou >= self.match_thresh:
                tr = self.tracked_objects[best_t_idx]
                self._update_track_state(tr, det, frame_idx, timestamp)
                matched_tracks_stage2.add(best_t_idx)
                assigned_results.append(tr)

        # Spawn new tracks from unmatched high-confidence detections
        for d_idx, det in enumerate(dets_high):
            if d_idx not in matched_dets_stage1:
                cx = det.x + det.width / 2.0
                cy = det.y + det.height / 2.0
                epoch_t = parse_iso_or_epoch(timestamp)
                if epoch_t is None and timestamp is not None:
                    epoch_t = time.time()

                initial_point = {
                    "frame": frame_idx,
                    "t": timestamp,
                    "epoch": epoch_t,
                    "center_x": round(cx, 4),
                    "center_y": round(cy, 4),
                    "bbox": {
                        "x": round(det.x, 4),
                        "y": round(det.y, 4),
                        "width": round(det.width, 4),
                        "height": round(det.height, 4),
                    },
                    "vx": 0.0,
                    "vy": 0.0,
                    "speed": 0.0,
                    "ax": 0.0,
                    "ay": 0.0,
                    "accel": 0.0,
                    "direction": 0.0,
                }

                new_track = TrackedObject(
                    track_id=self._new_track_id(),
                    source_id=self.source_id,
                    class_name=det.class_name,
                    confidence=det.confidence,
                    x=det.x,
                    y=det.y,
                    width=det.width,
                    height=det.height,
                    center_x=cx,
                    center_y=cy,
                    misses=0,
                    hits=1,
                    history=[initial_point],
                    velocity=0.0,
                    velocity_mag=0.0,
                    vx=0.0,
                    vy=0.0,
                    acceleration_mag=0.0,
                    ax=0.0,
                    ay=0.0,
                    direction=0.0,
                    first_timestamp=timestamp,
                    last_timestamp=timestamp,
                    first_epoch=epoch_t,
                    last_epoch=epoch_t,
                    duration_seconds=0.0,
                    dwell_seconds=0.0,
                    dwell_anchor_x=cx,
                    dwell_anchor_y=cy,
                    dwell_start_epoch=epoch_t,
                    is_stationary=True,
                    detection=det,
                )
                self.tracked_objects.append(new_track)
                assigned_results.append(new_track)
                self.tracks_created_total += 1

        # Age out unmatched tracks
        all_matched = matched_tracks_stage1.union(matched_tracks_stage2)
        for t_idx, tr in enumerate(self.tracked_objects):
            if t_idx not in all_matched and tr not in assigned_results:
                tr.misses += 1
                tr.detection = None

        # Filter out tracks exceeding max_misses
        lost_tracks = [t for t in self.tracked_objects if t.misses > self.max_misses]
        self.tracks_lost_total += len(lost_tracks)
        self.tracked_objects = [t for t in self.tracked_objects if t.misses <= self.max_misses]

        return assigned_results

    def get_stats(self) -> dict:
        active = [t for t in self.tracked_objects if t.misses == 0]
        coasting = [t for t in self.tracked_objects if t.misses > 0]
        return {
            "source_id": self.source_id,
            "active_tracks_count": len(active),
            "coasting_tracks_count": len(coasting),
            "total_tracked_objects": len(self.tracked_objects),
            "tracks_created_total": self.tracks_created_total,
            "tracks_recovered_total": self.tracks_recovered_total,
            "tracks_lost_total": self.tracks_lost_total,
            "next_id_int": self._next_id_int,
        }

    def _update_track_state(
        self,
        tr: TrackedObject,
        det: Detection,
        frame_idx: int,
        timestamp: Optional[str]
    ) -> None:
        prev_cx, prev_cy = tr.center_x, tr.center_y
        new_cx = det.x + det.width / 2.0
        new_cy = det.y + det.height / 2.0

        dx = new_cx - prev_cx
        dy = new_cy - prev_cy
        spatial_dist = math.hypot(dx, dy)

        curr_epoch = parse_iso_or_epoch(timestamp)
        if curr_epoch is None and timestamp is not None:
            curr_epoch = time.time()

        # Determine dt (time delta in seconds)
        # If timestamp is provided, calculate actual dt from epochs.
        # If timestamp is not provided, fall back to nominal dt = 1.0 (per-frame normalized velocity).
        dt = 1.0
        has_real_timestamps = False
        if curr_epoch is not None and tr.last_epoch is not None:
            raw_dt = curr_epoch - tr.last_epoch
            if raw_dt > 0.0005:
                dt = raw_dt
                has_real_timestamps = True
            elif raw_dt <= 0.0:
                # Same timestamp or non-monotonic: safe minimum epsilon
                dt = 0.001
        elif curr_epoch is not None and tr.last_epoch is None:
            tr.last_epoch = curr_epoch

        # --- 1. Velocity Calculation with Noise Deadband ---
        # When spatial movement is below jitter threshold, treat as stationary
        JITTER_THRESHOLD = 0.0025  # 0.25% normalized coordinate shift
        if spatial_dist < JITTER_THRESHOLD:
            raw_vx = 0.0
            raw_vy = 0.0
            raw_vmag = 0.0
        else:
            raw_vx = dx / dt
            raw_vy = dy / dt
            raw_vmag = math.hypot(raw_vx, raw_vy)

        # EMA smoothing for velocity (alpha = 0.70)
        # Suppresses transient bounding box wobble while responding quickly to real movement
        ALPHA = 0.70
        if tr.hits <= 1:
            smoothed_vx = raw_vx
            smoothed_vy = raw_vy
            smoothed_vmag = raw_vmag
        else:
            smoothed_vx = ALPHA * raw_vx + (1.0 - ALPHA) * tr.vx
            smoothed_vy = ALPHA * raw_vy + (1.0 - ALPHA) * tr.vy
            smoothed_vmag = math.hypot(smoothed_vx, smoothed_vy)

        # --- 2. Acceleration Calculation ---
        # If track was coasting across missing frames or dt > 2.0s, reset acceleration to avoid derivative spikes
        BETA = 0.60
        if tr.misses > 0 or dt > 2.0 or smoothed_vmag < 0.001:
            smoothed_ax = 0.0
            smoothed_ay = 0.0
            smoothed_amag = 0.0
        else:
            dvx = smoothed_vx - tr.vx
            dvy = smoothed_vy - tr.vy
            raw_ax = dvx / dt
            raw_ay = dvy / dt
            raw_amag = math.hypot(raw_ax, raw_ay)

            if tr.hits <= 2:
                smoothed_ax = raw_ax
                smoothed_ay = raw_ay
                smoothed_amag = raw_amag
            else:
                smoothed_ax = BETA * raw_ax + (1.0 - BETA) * tr.ax
                smoothed_ay = BETA * raw_ay + (1.0 - BETA) * tr.ay
                smoothed_amag = math.hypot(smoothed_ax, smoothed_ay)

        # --- 3. Direction (Bearing) Calculation ---
        # Navigation / Cartesian convention: 0 = East (+x), 90 = North (-y in image coords),
        # 180 = West (-x), 270 = South (+y in image coords)
        # Note: image y grows downwards, so vy downwards means dy > 0. Standard math atan2(-dy, dx).
        if smoothed_vmag > 0.005 or spatial_dist > JITTER_THRESHOLD:
            angle = math.degrees(math.atan2(-smoothed_vy, smoothed_vx)) % 360.0
            tr.direction = angle
        # If object is stationary, retain previous direction

        # Update kinematic state
        tr.vx = smoothed_vx
        tr.vy = smoothed_vy
        tr.velocity_mag = smoothed_vmag
        tr.velocity = smoothed_vmag  # Backward compatibility
        tr.ax = smoothed_ax
        tr.ay = smoothed_ay
        tr.acceleration_mag = smoothed_amag

        # --- 4. Track Age / Duration ---
        if curr_epoch is not None and tr.first_epoch is not None:
            tr.duration_seconds = max(0.0, curr_epoch - tr.first_epoch)
        elif has_real_timestamps and tr.first_epoch is not None:
            tr.duration_seconds = max(0.0, curr_epoch - tr.first_epoch)
        else:
            tr.duration_seconds = float(tr.hits) * (1.0 / 30.0)

        # --- 5. Dwell Time and Stationary State ---
        # Dwell time represents duration remaining stationary in the same local zone.
        # If an object is moving (velocity >= 0.02), it is in transit, not dwelling.
        DWELL_RADIUS = 0.04  # 4% of screen width/height
        dist_from_anchor = math.hypot(new_cx - tr.dwell_anchor_x, new_cy - tr.dwell_anchor_y)

        if smoothed_vmag < 0.02 and dist_from_anchor <= DWELL_RADIUS:
            if curr_epoch is not None and tr.dwell_start_epoch is not None:
                tr.dwell_seconds = max(0.0, curr_epoch - tr.dwell_start_epoch)
            else:
                tr.dwell_seconds += dt
            tr.is_stationary = True
        else:
            # Object is moving or has shifted out of anchor zone
            tr.dwell_anchor_x = new_cx
            tr.dwell_anchor_y = new_cy
            tr.dwell_start_epoch = curr_epoch
            tr.dwell_seconds = 0.0
            tr.is_stationary = False

        # --- 6. Update Position, Detection, and Timestamps ---
        tr.x = det.x
        tr.y = det.y
        tr.width = det.width
        tr.height = det.height
        tr.center_x = new_cx
        tr.center_y = new_cy
        tr.confidence = det.confidence
        tr.hits += 1
        if tr.misses > 0:
            self.tracks_recovered_total += 1
        tr.misses = 0
        tr.detection = det
        tr.last_timestamp = timestamp
        tr.last_epoch = curr_epoch

        # --- 7. Trajectory History ---
        tr.history.append({
            "frame": frame_idx,
            "t": timestamp,
            "epoch": curr_epoch,
            "center_x": round(new_cx, 4),
            "center_y": round(new_cy, 4),
            "bbox": {
                "x": round(det.x, 4),
                "y": round(det.y, 4),
                "width": round(det.width, 4),
                "height": round(det.height, 4),
            },
            "vx": round(tr.vx, 4),
            "vy": round(tr.vy, 4),
            "speed": round(tr.velocity_mag, 4),
            "ax": round(tr.ax, 4),
            "ay": round(tr.ay, 4),
            "accel": round(tr.acceleration_mag, 4),
            "direction": round(tr.direction, 2),
        })
        if len(tr.history) > self.max_history:
            tr.history = tr.history[-self.max_history:]


class IOUTracker:
    """One instance per source_id. Call update() once per frame, in order."""

    def __init__(self, source_id: str, iou_threshold: float = 0.3, max_misses: int = 5,
                 state_dir: Optional[Path | str] = None):
        self.source_id = source_id
        self.iou_threshold = iou_threshold
        self.max_misses = max_misses
        self.tracks: list[Track] = []
        self.state_dir = Path(state_dir) if state_dir else DEFAULT_STATE_DIR
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._restart_file = self.state_dir / f"{source_id}.restart_count"
        self._restart_count = self._load_and_bump_restart_count()

    def _load_and_bump_restart_count(self) -> int:
        count = 0
        if self._restart_file.exists():
            count = int(self._restart_file.read_text().strip() or 0)
        count += 1
        self._restart_file.write_text(str(count))
        return count

    def _new_track_id(self) -> str:
        # Namespacing by source_id + restart_count + a fresh uuid guarantees
        # no collision with IDs issued before a restart.
        return f"{self.source_id}-r{self._restart_count}-{uuid.uuid4().hex[:8]}"

    def update(self, detections: list[Detection]) -> list[tuple[Detection, str]]:
        """Match detections to existing tracks, age out stale tracks, and
        return (detection, track_id) pairs for this frame."""
        assigned: list[tuple[Detection, str]] = []
        used_tracks: set[int] = set()

        for det in detections:
            best_iou, best_idx = 0.0, -1
            for i, tr in enumerate(self.tracks):
                if i in used_tracks or tr.class_name != det.class_name:
                    continue
                score = _iou(det, tr)
                if score > best_iou:
                    best_iou, best_idx = score, i

            if best_idx >= 0 and best_iou >= self.iou_threshold:
                tr = self.tracks[best_idx]
                tr.x, tr.y, tr.width, tr.height = det.x, det.y, det.width, det.height
                tr.misses = 0
                used_tracks.add(best_idx)
                assigned.append((det, tr.track_id))
            else:
                new_id = self._new_track_id()
                self.tracks.append(Track(new_id, det.class_name, det.x, det.y, det.width, det.height))
                assigned.append((det, new_id))

        # age out unmatched tracks
        for i, tr in enumerate(self.tracks):
            if i not in used_tracks:
                tr.misses += 1
        self.tracks = [t for t in self.tracks if t.misses <= self.max_misses]

        return assigned

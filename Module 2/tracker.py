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
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from detector import Detection

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "data" / "tracker_state"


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
    misses: int = 0
    hits: int = 1
    history: List[dict] = field(default_factory=list)
    velocity: float = 0.0          # Normalized coordinate speed per frame
    direction: float = 0.0         # Degrees [0.0, 360.0), 0 = East, 90 = North
    detection: Optional[Detection] = None

    def to_dict(self) -> dict:
        return {
            "track_id": self.track_id,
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
            "velocity": round(self.velocity, 4),
            "direction": round(self.direction, 2),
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
    """Computes similarity combining IOU with center proximity."""
    iou_score = _iou(det, tr)
    if iou_score > 1e-4:
        return iou_score
    # Proximity fallback for fast movement across frames:
    det_cx = det.x + det.width / 2.0
    det_cy = det.y + det.height / 2.0
    tr_cx = tr.center_x if isinstance(tr, TrackedObject) else (tr.x + tr.width / 2.0)
    tr_cy = tr.center_y if isinstance(tr, TrackedObject) else (tr.y + tr.height / 2.0)
    dist = math.hypot(det_cx - tr_cx, det_cy - tr_cy)
    if dist < 0.35:
        return max(0.0, 1.0 - (dist / 0.35)) * distance_weight
    return 0.0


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
                new_track = TrackedObject(
                    track_id=self._new_track_id(),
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
                    history=[{"center_x": cx, "center_y": cy, "frame": frame_idx, "t": timestamp}],
                    velocity=0.0,
                    direction=0.0,
                    detection=det,
                )
                self.tracked_objects.append(new_track)
                assigned_results.append(new_track)

        # Age out unmatched tracks
        all_matched = matched_tracks_stage1.union(matched_tracks_stage2)
        for t_idx, tr in enumerate(self.tracked_objects):
            if t_idx not in all_matched and tr not in assigned_results:
                tr.misses += 1
                tr.detection = None

        # Filter out tracks exceeding max_misses
        self.tracked_objects = [t for t in self.tracked_objects if t.misses <= self.max_misses]

        return assigned_results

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

        # Calculate kinematics
        dx = new_cx - prev_cx
        dy = new_cy - prev_cy
        dist = math.hypot(dx, dy)
        tr.velocity = dist

        if dist > 1e-4:
            # Angle in degrees (0 = East, 90 = North in image coord where y is down)
            angle = math.degrees(math.atan2(-dy, dx)) % 360.0
            tr.direction = angle

        tr.x = det.x
        tr.y = det.y
        tr.width = det.width
        tr.height = det.height
        tr.center_x = new_cx
        tr.center_y = new_cy
        tr.confidence = det.confidence
        tr.hits += 1
        tr.misses = 0
        tr.detection = det

        tr.history.append({
            "center_x": round(new_cx, 4),
            "center_y": round(new_cy, 4),
            "frame": frame_idx,
            "t": timestamp,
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

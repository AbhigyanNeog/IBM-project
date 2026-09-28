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
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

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


def _iou(a: Detection, b: Track) -> float:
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

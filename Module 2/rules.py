"""
Local Anomaly Rules and Region of Interest (ROI) Engine for Module 2 (Unit AI).

Per the specification (Step 5):
"Separate observation from anomaly rules. A missing object or restricted-zone
entry is a configured local condition, not a universal truth."

Inputs:
- Per-source region of interest (ROI) and detection thresholds.
- Tracks and detections from the current frame.

Outputs:
- Optional local_condition flag attached to UnitEvent (e.g. 'restricted_zone_entry',
  'stationary_dwell', 'unexpected_disappearance') without altering empirical facts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
from detector import Detection


@dataclass
class NormalizedRect:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def contains_point(self, px: float, py: float) -> bool:
        return self.x_min <= px <= self.x_max and self.y_min <= py <= self.y_max

    def intersects(self, x: float, y: float, w: float, h: float) -> bool:
        # Check intersection with normalized bounding box
        return not (x + w < self.x_min or x > self.x_max or y + h < self.y_min or y > self.y_max)


@dataclass
class SourceRuleConfig:
    source_id: str
    restricted_zones: Dict[str, NormalizedRect] = field(default_factory=dict)
    min_confidence_per_class: Dict[str, float] = field(default_factory=dict)
    track_dwell_limit_frames: int = 50  # Flag if an object stays in restricted zone too long
    expected_classes: Set[str] = field(default_factory=set)


class LocalRuleEngine:
    """Evaluates local anomaly rules per camera stream."""

    def __init__(self, config: Optional[SourceRuleConfig] = None):
        self.config = config or SourceRuleConfig(source_id="default")
        # Track dwell count inside restricted zones: {track_id: count}
        self._zone_dwell_counts: Dict[str, int] = {}
        # Track last seen frame for expected classes
        self._class_seen_history: Dict[str, int] = {}

    def evaluate(self, detection: Detection, track_id: str, frame_seq: int) -> Optional[str]:
        """
        Evaluate if a detection/track triggers a local anomaly condition.
        Returns a condition string or None.
        """
        # 1. Check Restricted Zone Intrusion
        center_x = detection.x + (detection.width / 2.0)
        center_y = detection.y + (detection.height / 2.0)

        for zone_name, zone in self.config.restricted_zones.items():
            if zone.contains_point(center_x, center_y) or zone.intersects(
                detection.x, detection.y, detection.width, detection.height
            ):
                dwell = self._zone_dwell_counts.get(track_id, 0) + 1
                self._zone_dwell_counts[track_id] = dwell
                if dwell >= self.config.track_dwell_limit_frames:
                    return f"zone_dwell_exceeded:{zone_name}"
                return f"restricted_zone_entry:{zone_name}"

        # Reset dwell if outside restricted zone
        if track_id in self._zone_dwell_counts:
            self._zone_dwell_counts[track_id] = 0

        return None

    def check_missing_expected_objects(self, active_classes: Set[str], frame_seq: int, max_missing_frames: int = 30) -> List[str]:
        """Check if any permanently expected object has gone missing."""
        missing = []
        for exp in self.config.expected_classes:
            if exp in active_classes:
                self._class_seen_history[exp] = frame_seq
            else:
                last_seen = self._class_seen_history.get(exp, 0)
                if (frame_seq - last_seen) > max_missing_frames:
                    missing.append(f"missing_expected_object:{exp}")
        return missing

import math
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import UnitEventPayload, BoundingRegion
    from .config import config
except (ImportError, ValueError):
    from src.models import UnitEventPayload, BoundingRegion
    from src.config import config


def parse_iso_utc(ts: str) -> datetime:
    """Parses ISO 8601 UTC timestamp ending in Z or offset."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def calculate_3d_distance(pos1, pos2) -> float:
    """Calculates Euclidean distance between two 3D spatial points."""
    if not pos1 or not pos2:
        return float("inf")
    dx = pos1.x - pos2.x
    dy = pos1.y - pos2.y
    dz = pos1.z - pos2.z
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def calculate_2d_iou(box1: BoundingRegion, box2: BoundingRegion) -> float:
    """Calculates Intersection over Union (IoU) of two bounding boxes."""
    x1_min, y1_min = box1.x, box1.y
    x1_max, y1_max = box1.x + box1.width, box1.y + box1.height

    x2_min, y2_min = box2.x, box2.y
    x2_max, y2_max = box2.x + box2.width, box2.y + box2.height

    inter_x_min = max(x1_min, x2_min)
    inter_y_min = max(y1_min, y2_min)
    inter_x_max = min(x1_max, x2_max)
    inter_y_max = min(y1_max, y2_max)

    inter_w = max(0.0, inter_x_max - inter_x_min)
    inter_h = max(0.0, inter_y_max - inter_y_min)
    intersection = inter_w * inter_h

    area1 = box1.width * box1.height
    area2 = box2.width * box2.height
    union = area1 + area2 - intersection

    if union <= 0:
        return 0.0
    return intersection / union


class EntityCluster:
    def __init__(self, primary_event: UnitEventPayload):
        self.cluster_id: str = f"cluster-{primary_event.event_id[:8]}"
        self.primary_class: str = primary_event.class_name
        self.zone: str = primary_event.region.zone or "ZONE_DEFAULT"
        self.supporting_events: List[UnitEventPayload] = [primary_event]
        self.contradicting_events: List[UnitEventPayload] = []
        self.last_updated: datetime = parse_iso_utc(primary_event.observed_at)

    def matches(self, event: UnitEventPayload, max_time_diff_sec: float) -> Tuple[bool, bool]:
        """
        Determines whether an incoming event relates to this cluster.
        Returns (is_match, is_contradiction).
        """
        event_time = parse_iso_utc(event.observed_at)
        time_diff = abs((event_time - self.last_updated).total_seconds())

        if time_diff > max_time_diff_sec:
            return False, False

        # Zone / Spatial check
        event_zone = event.region.zone or "ZONE_DEFAULT"
        same_zone = (event_zone == self.zone)

        # 3D spatial check if available
        is_spatially_close = False
        if (event.region.spatial_coordinates and
                self.supporting_events[0].region.spatial_coordinates):
            dist = calculate_3d_distance(
                event.region.spatial_coordinates,
                self.supporting_events[0].region.spatial_coordinates
            )
            is_spatially_close = (dist <= config.spatial_distance_threshold_m)
        elif same_zone:
            # Fallback to 2D IoU or same zone
            iou = calculate_2d_iou(self.supporting_events[-1].region, event.region)
            is_spatially_close = (iou >= config.spatial_overlap_iou_threshold or same_zone)

        if not is_spatially_close:
            return False, False

        # Class compatibility
        class_compatible = (
            event.class_name.lower() == self.primary_class.lower() or
            (event.class_name.lower() in ["bag", "backpack", "suitcase"] and self.primary_class.lower() in ["bag", "backpack", "suitcase"])
        )

        # Contradiction condition:
        # Same zone/space observed at the same time, but event reports 'clear' or conflicting class with high confidence
        if not class_compatible:
            if event.class_name.lower() in ["clear", "background", "empty"]:
                return True, True  # Contradiction: observer claims zone is empty
            # If classes clash (e.g. chair vs backpack), could be contradiction or separate object
            return False, False

        return True, False

    def add_event(self, event: UnitEventPayload, is_contradiction: bool = False):
        if is_contradiction:
            self.contradicting_events.append(event)
        else:
            self.supporting_events.append(event)
            event_time = parse_iso_utc(event.observed_at)
            if event_time > self.last_updated:
                self.last_updated = event_time


class EntityMatcher:
    def __init__(self, time_window_sec: Optional[float] = None):
        self.time_window_sec = time_window_sec or config.time_window_seconds
        self.active_clusters: List[EntityCluster] = []

    def match_and_cluster(self, event: UnitEventPayload) -> EntityCluster:
        """
        Matches an incoming UnitEvent against existing clusters or initiates a new cluster.
        Prunes expired clusters outside the sliding window.
        """
        now = parse_iso_utc(event.observed_at)
        # Prune dead clusters older than 3x time window
        self.active_clusters = [
            c for c in self.active_clusters
            if abs((now - c.last_updated).total_seconds()) <= (self.time_window_sec * 3)
        ]

        # Attempt to match with existing cluster
        for cluster in self.active_clusters:
            is_match, is_contradiction = cluster.matches(event, self.time_window_sec)
            if is_match:
                cluster.add_event(event, is_contradiction)
                return cluster

        # If no match, create new cluster
        new_cluster = EntityCluster(event)
        self.active_clusters.append(new_cluster)
        return new_cluster

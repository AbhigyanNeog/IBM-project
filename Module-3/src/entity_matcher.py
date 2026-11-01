import math
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import UnitEventPayload, BoundingRegion
    from .config import config
    from .osm_resolver import haversine_distance_m
except (ImportError, ValueError):
    from src.models import UnitEventPayload, BoundingRegion
    from src.config import config
    from src.osm_resolver import haversine_distance_m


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


# Taxonomical class equivalence families covering VisDrone-DET, VisDrone-MOT, MOT17, and Lab Surveillance
CLASS_FAMILIES: List[Set[str]] = [
    {"person", "pedestrian", "people", "static person"},
    {"bag", "backpack", "suitcase"},
    {"box", "crate"},
    {"car", "van", "truck", "bus", "automobile", "vehicle"},
    {"motor", "motorcycle", "motorbike"},
    {"bicycle", "bike", "tricycle", "awning-tricycle", "person on bike"}
]


def are_classes_compatible(cls1: str, cls2: str) -> bool:
    """Determines whether two detection classes represent the same target entity."""
    c1, c2 = cls1.lower().strip(), cls2.lower().strip()
    if c1 == c2:
        return True
    for family in CLASS_FAMILIES:
        if c1 in family and c2 in family:
            return True
    return False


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

        # 1. Geodetic GPS check if lat/lon provided (OpenStreetMap Southern Zone coordinates)
        is_spatially_close = False
        first_ref_pos = self.supporting_events[0].region.spatial_coordinates
        ev_pos = event.region.spatial_coordinates

        if (ev_pos and ev_pos.lat is not None and ev_pos.lon is not None and
                first_ref_pos and first_ref_pos.lat is not None and first_ref_pos.lon is not None):
            gps_dist = haversine_distance_m(ev_pos.lat, ev_pos.lon, first_ref_pos.lat, first_ref_pos.lon)
            is_spatially_close = (gps_dist <= config.osm_gps_distance_threshold_m)

        # 2. Local 3D Cartesian check if available
        elif ev_pos and first_ref_pos:
            dist = calculate_3d_distance(ev_pos, first_ref_pos)
            is_spatially_close = (dist <= config.spatial_distance_threshold_m)

        # 3. Fallback to 2D Bounding Box IoU or same zone
        elif same_zone:
            iou = calculate_2d_iou(self.supporting_events[-1].region, event.region)
            is_spatially_close = (iou >= config.spatial_overlap_iou_threshold or same_zone)

        if not is_spatially_close:
            return False, False

        # Class compatibility across VisDrone / MOT17 taxonomies
        class_compatible = are_classes_compatible(event.class_name, self.primary_class)

        # Contradiction condition:
        # Same zone/space observed at the same time, but event reports 'clear' / 'empty'
        if not class_compatible:
            if event.class_name.lower() in ["clear", "background", "empty"]:
                return True, True  # Contradiction: observer claims zone is empty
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

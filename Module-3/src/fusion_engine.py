import math
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import (
        UnitEventPayload,
        SourceHealthPayload,
        HealthState,
        SpatialEstimate,
    )
    from .config import config
    from .entity_matcher import EntityCluster, parse_iso_utc
except (ImportError, ValueError):
    from src.models import (
        UnitEventPayload,
        SourceHealthPayload,
        HealthState,
        SpatialEstimate,
    )
    from src.config import config
    from src.entity_matcher import EntityCluster, parse_iso_utc


class FusionEngine:
    def __init__(self, source_health_registry: Optional[Dict[str, SourceHealthPayload]] = None):
        self.source_health: Dict[str, SourceHealthPayload] = source_health_registry or {}

    def update_source_health(self, health_event: SourceHealthPayload):
        """Updates internal registry of camera/source reliability."""
        self.source_health[health_event.source_id] = health_event

    def get_source_reliability(self, source_id: str) -> float:
        """Determines reliability multiplier [0.0, 1.0] from current source health state."""
        if source_id not in self.source_health:
            return 0.80  # Default assumed reliability for unmonitored source

        state = self.source_health[source_id].state
        if state == HealthState.HEALTHY:
            return 1.0
        elif state == HealthState.DEGRADED:
            return 0.65
        elif state == HealthState.STALE:
            return 0.35
        else:
            return 0.0

    def compute_freshness_weight(self, observation_time: datetime, reference_time: datetime) -> float:
        """Computes exponential decay factor for time elapsed since observation."""
        dt = max(0.0, (reference_time - observation_time).total_seconds())
        # half-life formula: decay = 2^(-dt / t_half)
        t_half = config.freshness_half_life_seconds
        decay = math.pow(2.0, -dt / t_half)
        return max(0.05, min(1.0, decay))

    # --- BASELINE METHOD (for comparative evaluation & ablations) ---
    def fuse_baseline_rule(self, cluster: EntityCluster) -> Tuple[float, SpatialEstimate]:
        """
        Deterministic baseline: unweighted arithmetic mean of detection confidences,
        without freshness decay or health weighting.
        """
        if not cluster.supporting_events:
            return 0.0, SpatialEstimate(x=0.0, y=0.0, zone=cluster.zone, uncertainty_radius_m=1.0)

        confidences = [ev.confidence for ev in cluster.supporting_events]
        avg_confidence = sum(confidences) / len(confidences)

        # Baseline spatial: average bounding box center
        avg_x = sum(ev.region.x + ev.region.width / 2.0 for ev in cluster.supporting_events) / len(cluster.supporting_events)
        avg_y = sum(ev.region.y + ev.region.height / 2.0 for ev in cluster.supporting_events) / len(cluster.supporting_events)

        return avg_confidence, SpatialEstimate(
            x=round(avg_x, 2),
            y=round(avg_y, 2),
            z=0.0,
            zone=cluster.zone,
            uncertainty_radius_m=0.8
        )

    # --- PROPOSED PROVENANCE-WEIGHTED FUSION METHOD ---
    def fuse_provenance_weighted(
        self,
        cluster: EntityCluster,
        current_time: Optional[datetime] = None
    ) -> Tuple[float, SpatialEstimate, List[str]]:
        """
        Proposed Method: Evidence aggregation weighted by (1) detector confidence,
        (2) source health reliability, and (3) freshness decay, with explicit
        contradiction reduction, GPS geodetic centroid calculation, and uncertainty calibration.
        """
        now = current_time or datetime.now(timezone.utc)
        if not cluster.supporting_events:
            return 0.0, SpatialEstimate(x=0.0, y=0.0, zone=cluster.zone, uncertainty_radius_m=2.0), []

        weighted_conf_sum = 0.0
        total_weight = 0.0
        unique_sources = set()

        # Spatial centroid accumulators
        x_sum, y_sum, z_sum = 0.0, 0.0, 0.0
        lat_sum, lon_sum, gps_weight = 0.0, 0.0, 0.0

        for ev in cluster.supporting_events:
            obs_time = parse_iso_utc(ev.observed_at)
            freshness = self.compute_freshness_weight(obs_time, now)
            source_rel = self.get_source_reliability(ev.source_id)
            unique_sources.add(ev.source_id)

            # Combined weight
            w = freshness * source_rel
            weighted_conf_sum += ev.confidence * w
            total_weight += w

            # Accumulate spatial coordinates
            if ev.region.spatial_coordinates:
                x_sum += ev.region.spatial_coordinates.x * w
                y_sum += ev.region.spatial_coordinates.y * w
                z_sum += ev.region.spatial_coordinates.z * w

                # WGS-84 Geodetic Coordinates (OpenStreetMap Southern Zone)
                if ev.region.spatial_coordinates.lat is not None and ev.region.spatial_coordinates.lon is not None:
                    lat_sum += ev.region.spatial_coordinates.lat * w
                    lon_sum += ev.region.spatial_coordinates.lon * w
                    gps_weight += w
            else:
                x_sum += (ev.region.x + ev.region.width / 2.0) * w
                y_sum += (ev.region.y + ev.region.height / 2.0) * w

        if total_weight > 0:
            base_fused_conf = weighted_conf_sum / total_weight
            est_x = x_sum / total_weight
            est_y = y_sum / total_weight
            est_z = z_sum / total_weight
        else:
            base_fused_conf = 0.0
            est_x, est_y, est_z = 0.0, 0.0, 0.0

        est_lat = round(lat_sum / gps_weight, 7) if gps_weight > 0 else None
        est_lon = round(lon_sum / gps_weight, 7) if gps_weight > 0 else None

        # Multi-source bonus: 2 or more distinct cameras confirming increases evidential certainty
        source_diversity_bonus = min(0.15, (len(unique_sources) - 1) * 0.08)
        fused_conf = base_fused_conf + source_diversity_bonus

        # Contradiction Penalty
        if cluster.contradicting_events:
            con_penalty = min(0.60, len(cluster.contradicting_events) * config.contradiction_penalty_factor)
            fused_conf = max(0.05, fused_conf * (1.0 - con_penalty))

        # Clamp confidence to [0.0, 1.0]
        fused_conf = min(1.0, max(0.0, round(fused_conf, 4)))

        # Uncertainty radius is inversely related to multi-source consensus
        uncertainty_radius = max(0.2, 1.0 - (0.3 * len(unique_sources)))
        if cluster.contradicting_events:
            uncertainty_radius += 0.5

        spatial_estimate = SpatialEstimate(
            x=round(est_x, 2),
            y=round(est_y, 2),
            z=round(est_z, 2),
            zone=cluster.zone,
            uncertainty_radius_m=round(uncertainty_radius, 2),
            lat=est_lat,
            lon=est_lon,
            geodetic_crs="EPSG:4326" if est_lat is not None else None
        )

        return fused_conf, spatial_estimate, sorted(list(unique_sources))

import math
import os
import sys
from datetime import datetime, timezone
from typing import Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import RiskLevel
    from .config import config
    from .entity_matcher import EntityCluster, parse_iso_utc
except (ImportError, ValueError):
    from src.models import RiskLevel
    from src.config import config
    from src.entity_matcher import EntityCluster, parse_iso_utc


class RiskScorer:
    def __init__(self):
        self.class_priors = config.class_threat_priors
        self.zone_weights = config.zone_sensitivity_weights

    def calculate_risk(
        self,
        cluster: EntityCluster,
        current_time: datetime
    ) -> Tuple[RiskLevel, float]:
        """
        Calculates operational risk score independently from evidential confidence.
        Combines:
        1. Class Threat Prior (calibrated for VisDrone vehicles, MOT17 pedestrians, luggage)
        2. Zone Sensitivity Weight (incorporating OpenStreetMap Southern Zone layers)
        3. Dwell / Temporal Persistence
        4. Explicit Anomaly Flags (unattended, restricted access, aerial reconnaissance)
        """
        cls_key = cluster.primary_class.lower()
        base_prior = self.class_priors.get(cls_key, self.class_priors.get("default", 0.40))

        zone_weight = self.zone_weights.get(cluster.zone, 1.0)

        # Calculate dwell time (persistence of entity in the scene)
        first_seen = parse_iso_utc(cluster.supporting_events[0].observed_at)
        last_seen = parse_iso_utc(cluster.supporting_events[-1].observed_at)
        dwell_seconds = max(0.0, (last_seen - first_seen).total_seconds())

        # Dwell modifier: objects/targets persistent or loitering for > 10s have higher risk factor
        dwell_factor = 1.0 + min(0.35, (dwell_seconds / 30.0) * 0.35)

        # Attribute-based anomaly bonuses
        anomaly_bonus = 0.0
        for ev in cluster.supporting_events:
            if ev.attributes:
                if ev.attributes.get("unattended", False):
                    anomaly_bonus = max(anomaly_bonus, 0.20)
                if ev.attributes.get("restricted_access", False):
                    anomaly_bonus = max(anomaly_bonus, 0.25)
                if ev.attributes.get("speed_anomaly", False):
                    anomaly_bonus = max(anomaly_bonus, 0.20)
                # In OpenStreetMap restricted areas, vehicles spotted via aerial reconnaissance carry elevated scrutiny
                if ev.attributes.get("aerial_recon", False) and cluster.zone.startswith("OSM_"):
                    anomaly_bonus = max(anomaly_bonus, 0.15)
                # Local condition anomaly mapping
                cond = ev.attributes.get("local_condition") or getattr(ev, "local_condition", None)
                if cond:
                    c_lower = str(cond).lower()
                    if "restricted" in c_lower or "unauthorized" in c_lower:
                        anomaly_bonus = max(anomaly_bonus, 0.25)
                    elif "unattended" in c_lower or "dwell" in c_lower or "loitering" in c_lower:
                        anomaly_bonus = max(anomaly_bonus, 0.20)
                    elif "speed" in c_lower or "fast" in c_lower:
                        anomaly_bonus = max(anomaly_bonus, 0.20)
                    else:
                        anomaly_bonus = max(anomaly_bonus, 0.15)

        # Final raw risk calculation
        raw_risk = (base_prior * (zone_weight / 1.5) * dwell_factor) + anomaly_bonus
        clamped_risk = min(1.0, max(0.0, round(raw_risk, 4)))

        # Map to qualitative RiskLevel
        if clamped_risk >= 0.85:
            level = RiskLevel.CRITICAL
        elif clamped_risk >= 0.60:
            level = RiskLevel.HIGH
        elif clamped_risk >= 0.30:
            level = RiskLevel.MEDIUM
        else:
            level = RiskLevel.LOW

        return level, clamped_risk

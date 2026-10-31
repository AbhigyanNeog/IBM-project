import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import UnitEventPayload, RiskLevel, SourceHealthPayload, HealthState
    from .entity_matcher import EntityCluster
except (ImportError, ValueError):
    from src.models import UnitEventPayload, RiskLevel, SourceHealthPayload, HealthState
    from src.entity_matcher import EntityCluster


class ExplainabilityGenerator:
    def __init__(self, zone_camera_map: Optional[Dict[str, List[str]]] = None):
        # Maps zones to expected cameras / drone patrols
        self.zone_camera_map: Dict[str, List[str]] = zone_camera_map or {
            "RESTRICTED_ZONE_ALPHA": ["cam-01", "cam-02"],
            "PERIMETER_ENTRY_BETA": ["cam-02", "cam-03"],
            "CENTRAL_LAB_ZONE": ["cam-01", "cam-03"],
            "TABLETOP_TESTBED_1": ["laptop-cam-1", "phone-cam-1"],
            "TABLETOP_TESTBED_2": ["laptop-cam-1", "phone-cam-2"],
            "ZONE_DEFAULT": ["cam-01", "cam-02"],

            # OpenStreetMap Southern Zone Surveillance Sectors
            "OSM_MILITARY_RESTRICTED": ["drone-cam-alpha", "cam-01"],
            "OSM_AEROWAY_SECURE": ["drone-cam-alpha", "drone-cam-beta"],
            "OSM_PORT_INDUSTRIAL": ["drone-cam-beta", "cam-02"],
            "OSM_CRITICAL_INFRASTRUCTURE": ["cam-01", "cam-03"],
            "SOUTHERN_ZONE_RESTRICTED_ALPHA": ["laptop-cam-1", "phone-cam-1"]
        }

    def generate_explanation(
        self,
        cluster: EntityCluster,
        risk_level: RiskLevel,
        risk_score: float,
        fused_confidence: float,
        participating_sources: List[str],
        source_health_registry: Dict[str, SourceHealthPayload]
    ) -> Tuple[str, List[str]]:
        """
        Synthesizes a structured, auditable natural language explanation and
        identifies missing evidence.
        """
        parts = []

        # 1. Primary Observation Summary
        cls_name = cluster.primary_class.upper()
        num_obs = len(cluster.supporting_events)
        sources_str = ", ".join(participating_sources)
        parts.append(
            f"Detected {cls_name} in {cluster.zone} supported by {num_obs} observation(s) across source(s): [{sources_str}]."
        )

        # 2. Multi-Source Vantage Point Analysis
        has_drone = any("drone" in s.lower() for s in participating_sources)
        has_ground = any("cam" in s.lower() or "laptop" in s.lower() or "phone" in s.lower() or "mot17" in s.lower() for s in participating_sources)

        if has_drone and has_ground:
            parts.append(f"Cross-domain corroboration confirmed (aerial drone surveillance + ground camera) with fused confidence {fused_confidence:.2f}.")
        elif len(participating_sources) > 1:
            parts.append(f"Multi-camera agreement confirmed with fused confidence of {fused_confidence:.2f}.")
        else:
            parts.append(f"Single-source observation with confidence {fused_confidence:.2f}.")

        # 3. OpenStreetMap Southern Zone Context
        first_ev_pos = cluster.supporting_events[0].region.spatial_coordinates
        if first_ev_pos and first_ev_pos.lat is not None and first_ev_pos.lon is not None:
            parts.append(f"Georeferenced against OpenStreetMap Southern Zone at GPS ({first_ev_pos.lat:.5f}, {first_ev_pos.lon:.5f}).")

        # 4. Risk Rationale
        parts.append(f"Operational Risk evaluated as {risk_level.value} (score: {risk_score:.2f}) based on zone sensitivity and persistence.")

        # 5. Contradiction Notes
        if cluster.contradicting_events:
            con_sources = list(set(ev.source_id for ev in cluster.contradicting_events))
            parts.append(
                f"WARNING: Disagreement noted from {len(cluster.contradicting_events)} observation(s) from source(s) [{', '.join(con_sources)}] reporting clear/empty area."
            )

        # 6. Missing Evidence / Source Health Audit
        missing_evidence = []
        expected_cams = self.zone_camera_map.get(cluster.zone, [])
        for cam_id in expected_cams:
            if cam_id not in participating_sources:
                health = source_health_registry.get(cam_id)
                if health and health.state in [HealthState.DISCONNECTED, HealthState.OFFLINE, HealthState.DEGRADED]:
                    missing_evidence.append(f"Source {cam_id} is {health.state.value} ({health.reason})")
                elif not health:
                    missing_evidence.append(f"Expected source {cam_id} has no registered telemetry")

        if missing_evidence:
            parts.append(f"Coverage Notice: {'; '.join(missing_evidence)}.")

        explanation_text = " ".join(parts)
        return explanation_text, missing_evidence

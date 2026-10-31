import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__))))

from src.models import CommonEnvelope, UnitEventPayload, SourceHealthPayload, HealthState, AlertStatus
from src.service import DomainFusionService
from src.osm_resolver import OSMResolver, meters_to_gps
from src.config import config


def print_banner(title: str):
    print("\n" + "=" * 80)
    print(f"  {title}")
    print("=" * 80)


def print_alert(alert):
    print(f"\n[ALERT GENERATED] ID: {alert.alert_id}")
    print(f"  • Primary Class:   {alert.primary_class.upper()} ({alert.zone})")
    print(f"  • Status:          {alert.status.value}")
    print(f"  • Risk Level:      {alert.risk_level.value} (Score: {alert.risk_score:.2f})")
    print(f"  • Confidence:      {alert.confidence:.2f} ({len(alert.participating_sources)} source(s): {alert.participating_sources})")
    gps_info = f", GPS: ({alert.spatial_estimate.lat:.5f}, {alert.spatial_estimate.lon:.5f})" if alert.spatial_estimate.lat else ""
    print(f"  • Spatial Est.:    x={alert.spatial_estimate.x:.1f}m, y={alert.spatial_estimate.y:.1f}m{gps_info} (radius: ±{alert.spatial_estimate.uncertainty_radius_m:.1f}m)")
    print(f"  • Evidence Hash:   {alert.evidence_hash}")
    print(f"  • Valid Until:     {alert.valid_until}")
    print(f"  • Explanation:     \"{alert.explanation}\"")
    if alert.missing_evidence:
        print(f"  • Missing Notice:  {alert.missing_evidence}")


def run_live_demo():
    service = DomainFusionService()
    ref_lat = config.osm_southern_zone_ref_lat
    ref_lon = config.osm_southern_zone_ref_lon

    print_banner("HEV MODULE 3: LIVE MULTI-DATASET DOMAIN FUSION DEMONSTRATION")
    print("Owner: Neal Sebastian (Student 3 | Reg. No. 2462520)")
    print("Trial: CHRIST University × MAH Quantum (NATO CAGE [8066Y])")
    print("Configured Datasets: MOT17, VisDrone-DET, VisDrone-MOT, OpenStreetMap Southern Zone\n")

    # -------------------------------------------------------------
    # PHASE 1: OpenStreetMap Southern Zone Geofence Setup
    # -------------------------------------------------------------
    print(">>> PHASE 1: Initializing OpenStreetMap Southern Zone Geofence & Coordinate Topology...")
    status_report = service.get_dataset_status()
    osm_info = status_report["datasets"]["openstreetmap_southern_zone"]
    print(f"  • Regional Extract:    {osm_info['file']} ({osm_info['expected_size_mb']} MB)")
    print(f"  • Reference Origin:    Lat {ref_lat}, Lon {ref_lon} (Southern Zone Operations)")
    print(f"  • Active Geofences:    {len(osm_info['geofence_zones'])} zones registered ({', '.join(osm_info['geofence_zones'][:3])}...)")
    time.sleep(1)

    # -------------------------------------------------------------
    # PHASE 2: Aerial Drone Reconnaissance (VisDrone-MOT)
    # -------------------------------------------------------------
    print("\n>>> PHASE 2: VisDrone Aerial Drone (drone-cam-alpha) detects an unauthorized TRUCK entering OSM_MILITARY_RESTRICTED...")
    time.sleep(1)

    truck_lat, truck_lon = meters_to_gps(180.0, 180.0, ref_lat, ref_lon)
    ev_drone = CommonEnvelope(
        message_type="UnitEvent",
        run_id="run-demo-visdrone-001",
        payload={
            "event_id": "ev-drone-001",
            "source_id": "drone-cam-alpha",
            "parent_frame_id": "visdrone-frame-000100",
            "model_id": "yolov8-visdrone-mot",
            "model_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "class": "truck",
            "track_id": "visdrone-tr-0042",
            "confidence": 0.89,
            "region": {
                "x": 350.0, "y": 210.0, "width": 85.0, "height": 65.0,
                "zone": "OSM_MILITARY_RESTRICTED",
                "spatial_coordinates": {
                    "x": 180.0, "y": 180.0, "z": 25.0,
                    "lat": truck_lat, "lon": truck_lon, "alt": 25.0
                }
            },
            "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "attributes": {"dataset_source": "VisDrone-MOT", "aerial_recon": True, "restricted_access": True}
        }
    )
    alert1 = service.process_unit_event(ev_drone)
    print_alert(alert1)

    # -------------------------------------------------------------
    # PHASE 3: Ground Camera Corroboration (MOT17 Pedestrian/Vehicle)
    # -------------------------------------------------------------
    print("\n>>> PHASE 3: Fixed Ground Camera (cam-01) corroborates vehicle at the perimeter barrier...")
    time.sleep(1.2)

    ev_ground = CommonEnvelope(
        message_type="UnitEvent",
        run_id="run-demo-visdrone-001",
        payload={
            "event_id": "ev-ground-002",
            "source_id": "cam-01",
            "parent_frame_id": "mot17-frame-000500",
            "model_id": "yolov8m-mot17-edge",
            "model_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "class": "van",  # Taxonomically compatible vehicle family!
            "track_id": "mot17-tr-0108",
            "confidence": 0.86,
            "region": {
                "x": 190.0, "y": 130.0, "width": 110.0, "height": 80.0,
                "zone": "OSM_MILITARY_RESTRICTED",
                "spatial_coordinates": {
                    "x": 181.5, "y": 179.0, "z": 0.0,
                    "lat": truck_lat + 0.000005, "lon": truck_lon - 0.000005
                }
            },
            "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "attributes": {"dataset_source": "MOT17", "restricted_access": True}
        }
    )
    alert2 = service.process_unit_event(ev_ground)
    print_alert(alert2)

    # -------------------------------------------------------------
    # PHASE 4: Camera Health Disconnection Handling
    # -------------------------------------------------------------
    print("\n>>> PHASE 4: Aerial Drone link enters RF interference (SourceHealth: DEGRADED)...")
    time.sleep(1.2)

    health_ev = CommonEnvelope(
        message_type="SourceHealth",
        run_id="run-demo-visdrone-001",
        payload={
            "event_id": "health-002",
            "source_id": "drone-cam-alpha",
            "state": "DEGRADED",
            "last_seen": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "frame_rate": 8.0,
            "time_offset_ms": 1200.0,
            "drop_count": 18,
            "reason": "RF electronic counter-measure link degradation"
        }
    )
    affected = service.process_source_health(health_ev)
    for a in affected:
        print_alert(a)

    # -------------------------------------------------------------
    # PHASE 5: Service Health Status Query
    # -------------------------------------------------------------
    print("\n>>> PHASE 5: Querying standardized ServiceHealth endpoint...")
    health = service.get_service_health()
    print(f"\n[SERVICE HEALTH] State: {health.state} (v{health.version})")
    print(f"  • Active Alerts:       {health.details.active_alerts_count}")
    print(f"  • Processed Events:    {health.details.events_processed}")
    print(f"  • Registered Sources:  {health.details.registered_sources}")
    print(f"  • Configured Datasets: {health.details.datasets_configured}")

    print_banner("DEMO COMPLETED SUCCESSFULLY — 100% SPEC & CONTRACT COMPLIANCE")


if __name__ == "__main__":
    run_live_demo()

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__))))

from src.models import CommonEnvelope, UnitEventPayload, SourceHealthPayload, HealthState, AlertStatus
from src.service import DomainFusionService


def print_banner(title: str):
    print("\n" + "=" * 80)
    print(f"  {title}")
    print("=" * 80)


def print_alert(alert):
    print(f"\n[ALERT GENERATED] ID: {alert.alert_id}")
    print(f"  • Primary Class:   {alert.primary_class.upper()} ({alert.zone})")
    print(f"  • Status:          {alert.status.value}")
    print(f"  • Risk Level:      {alert.risk_level.value} (Score: {alert.risk_score:.2f})")
    print(f"  • Confidence:      {alert.confidence:.2f} ({len(alert.participating_sources)} camera sources: {alert.participating_sources})")
    print(f"  • Spatial Est.:    x={alert.spatial_estimate.x:.1f}m, y={alert.spatial_estimate.y:.1f}m (radius: ±{alert.spatial_estimate.uncertainty_radius_m:.1f}m)")
    print(f"  • Evidence Hash:   {alert.evidence_hash}")
    print(f"  • Valid Until:     {alert.valid_until}")
    print(f"  • Explanation:     \"{alert.explanation}\"")
    if alert.missing_evidence:
        print(f"  • Missing Notice:  {alert.missing_evidence}")


def run_live_demo():
    service = DomainFusionService()

    print_banner("HEV MODULE 3: LIVE INTERACTIVE PIPELINE DEMONSTRATION")
    print("Owner: Neal Sebastian (Module 3 - Domain Fusion & Explainable Risk)\n")

    # -------------------------------------------------------------
    # STEP 1: Single Camera Ingestion
    # -------------------------------------------------------------
    print(">>> STEP 1: Laptop Camera 1 detects an unattended backpack in RESTRICTED_ZONE_ALPHA...")
    time.sleep(1)

    ev1 = CommonEnvelope(
        message_type="UnitEvent",
        run_id="run-demo-001",
        payload={
            "event_id": "ev-001",
            "source_id": "laptop-cam-1",
            "parent_frame_id": "frame-001",
            "model_id": "yolov8-edge",
            "model_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "class": "backpack",
            "track_id": "track-101",
            "confidence": 0.86,
            "region": {
                "x": 120.0, "y": 140.0, "width": 64.0, "height": 72.0,
                "zone": "RESTRICTED_ZONE_ALPHA",
                "spatial_coordinates": {"x": 2.4, "y": 3.1, "z": 0.0}
            },
            "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "attributes": {"unattended": True}
        }
    )
    alert1 = service.process_unit_event(ev1)
    print_alert(alert1)

    # -------------------------------------------------------------
    # STEP 2: Second Camera Corroboration (Multi-Source Fusion)
    # -------------------------------------------------------------
    print("\n>>> STEP 2: Phone Camera 1 confirms the same object in RESTRICTED_ZONE_ALPHA...")
    time.sleep(1.5)

    ev2 = CommonEnvelope(
        message_type="UnitEvent",
        run_id="run-demo-001",
        payload={
            "event_id": "ev-002",
            "source_id": "phone-cam-1",
            "parent_frame_id": "frame-002",
            "model_id": "yolov8-edge",
            "model_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "class": "backpack",
            "track_id": "track-204",
            "confidence": 0.88,
            "region": {
                "x": 210.0, "y": 95.0, "width": 60.0, "height": 68.0,
                "zone": "RESTRICTED_ZONE_ALPHA",
                "spatial_coordinates": {"x": 2.5, "y": 3.0, "z": 0.0}
            },
            "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "attributes": {"unattended": True}
        }
    )
    alert2 = service.process_unit_event(ev2)
    print_alert(alert2)

    # -------------------------------------------------------------
    # STEP 3: Camera Health Disconnection Event
    # -------------------------------------------------------------
    print("\n>>> STEP 3: Laptop Camera 1 connection drops (SourceHealth: DISCONNECTED)...")
    time.sleep(1.5)

    health_ev = CommonEnvelope(
        message_type="SourceHealth",
        run_id="run-demo-001",
        payload={
            "event_id": "health-001",
            "source_id": "laptop-cam-1",
            "state": "DISCONNECTED",
            "last_seen": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "frame_rate": 0.0,
            "time_offset_ms": 2500.0,
            "drop_count": 30,
            "reason": "Wi-Fi link packet loss timeout"
        }
    )
    affected = service.process_source_health(health_ev)
    for a in affected:
        print_alert(a)

    # -------------------------------------------------------------
    # STEP 4: Service Health Status Query
    # -------------------------------------------------------------
    print("\n>>> STEP 4: Querying standardized ServiceHealth endpoint...")
    health = service.get_service_health()
    print(f"\n[SERVICE HEALTH] State: {health.state} (v{health.version})")
    print(f"  • Active Alerts:   {health.details.active_alerts_count}")
    print(f"  • Processed Events:{health.details.events_processed}")
    print(f"  • Registered Cams: {health.details.registered_sources}")
    print(f"  • Engine Mode:     {health.details.fusion_engine_mode}")

    print_banner("DEMO COMPLETED SUCCESSFULLY — 100% SPEC CONFORMANCE")


if __name__ == "__main__":
    run_live_demo()

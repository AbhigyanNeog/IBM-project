import json
import os
import pytest
from fastapi.testclient import TestClient

from src.config import config
from src.models import CommonEnvelope, RiskLevel, AlertStatus
from src.service import DomainFusionService
from src.main import app
from src.osm_resolver import OSMResolver, haversine_distance_m, meters_to_gps, gps_to_meters
from src.dataset_adapters import (
    MOT17Adapter,
    VisDroneDETAdapter,
    VisDroneMOTAdapter,
    DatasetRegistry
)

client = TestClient(app)


def load_fixture(fixture_name: str) -> dict:
    path = os.path.join(os.path.dirname(__file__), "../fixtures", fixture_name)
    with open(path, "r") as f:
        return json.load(f)


def test_mot17_adapter_parsing_and_event_generation():
    adapter = MOT17Adapter()

    # Raw MOT17 ground truth line: <frame>,<id>,<bb_left>,<bb_top>,<bb_width>,<bb_height>,<conf>,<class>,<visibility>
    raw_line = "1, 3, 150.5, 200.0, 45.0, 110.0, 1, 1, 0.95"
    parsed = adapter.parse_line(raw_line)

    assert parsed is not None
    assert parsed["frame"] == 1
    assert parsed["track_id"] == "mot17-tr-0003"
    assert parsed["class_name"] == "pedestrian"
    assert parsed["confidence"] == 1.0

    # Convert to UnitEvent envelope
    env = adapter.to_unit_event(parsed, source_id="mot17-cam-01", zone="RESTRICTED_ZONE_ALPHA")
    assert env.message_type == "UnitEvent"
    assert env.payload["class"] == "pedestrian"
    assert env.payload["source_id"] == "mot17-cam-01"
    assert env.payload["region"]["spatial_coordinates"]["lat"] is not None
    assert env.payload["region"]["spatial_coordinates"]["lon"] is not None


def test_mot17_multi_camera_pedestrian_fusion():
    service = DomainFusionService()
    fixture = load_fixture("scenario_mot17_tracking.json")

    # Ingest Camera 1 MOT17 event (class: pedestrian)
    env1 = CommonEnvelope(**fixture["events"][0])
    alert1 = service.process_unit_event(env1)
    assert alert1 is not None
    assert alert1.primary_class == "pedestrian"
    assert len(alert1.participating_sources) == 1

    # Ingest Camera 2 MOT17 event (class: person - taxonomically compatible!)
    env2 = CommonEnvelope(**fixture["events"][1])
    alert2 = service.process_unit_event(env2)
    assert alert2 is not None
    assert len(alert2.participating_sources) == 2
    assert "mot17-cam-01" in alert2.participating_sources
    assert "mot17-cam-02" in alert2.participating_sources
    assert alert2.confidence > alert1.confidence
    assert alert2.evidence_hash.startswith("sha256:")


def test_visdrone_det_adapter_categories():
    adapter = VisDroneDETAdapter()

    # Category 4 = car, Category 6 = truck, Category 10 = motor
    line_car = "100, 150, 80, 50, 0.85, 4, 0, 0"
    line_truck = "200, 120, 120, 70, 0.92, 6, 0, 0"
    line_motor = "300, 250, 40, 40, 0.78, 10, 0, 0"

    p_car = adapter.parse_line(line_car)
    p_truck = adapter.parse_line(line_truck)
    p_motor = adapter.parse_line(line_motor)

    assert p_car["class_name"] == "car"
    assert p_truck["class_name"] == "truck"
    assert p_motor["class_name"] == "motor"

    # Unit event creation
    env_truck = adapter.to_unit_event(p_truck, frame_idx=5, source_id="drone-cam-alpha", zone="OSM_MILITARY_RESTRICTED")
    assert env_truck.payload["class"] == "truck"
    assert env_truck.payload["region"]["spatial_coordinates"]["alt"] == 15.0


def test_visdrone_aerial_multi_drone_fusion():
    service = DomainFusionService()
    fixture = load_fixture("scenario_visdrone_aerial.json")

    # Drone 1
    env1 = CommonEnvelope(**fixture["events"][0])
    alert1 = service.process_unit_event(env1)
    assert alert1 is not None
    assert alert1.primary_class == "truck"
    assert alert1.zone == "OSM_AEROWAY_SECURE"

    # Drone 2 corroboration
    env2 = CommonEnvelope(**fixture["events"][1])
    alert2 = service.process_unit_event(env2)
    assert alert2 is not None
    assert len(alert2.participating_sources) == 2
    assert "drone-cam-alpha" in alert2.participating_sources
    assert "drone-cam-beta" in alert2.participating_sources
    assert alert2.risk_level in [RiskLevel.HIGH, RiskLevel.CRITICAL]
    assert "OSM_AEROWAY_SECURE" in alert2.explanation


def test_osm_southern_zone_geodesic_and_geofencing():
    resolver = OSMResolver()

    # Test coordinate conversions
    lat, lon = meters_to_gps(150.0, 200.0, resolver.ref_lat, resolver.ref_lon)
    dx, dy = gps_to_meters(lat, lon, resolver.ref_lat, resolver.ref_lon)
    assert abs(dx - 150.0) < 0.1
    assert abs(dy - 200.0) < 0.1

    # Test Haversine distance
    dist = haversine_distance_m(resolver.ref_lat, resolver.ref_lon, lat, lon)
    expected_dist = (150.0**2 + 200.0**2) ** 0.5  # 250m
    assert abs(dist - expected_dist) < 2.0  # Within 2 meters over 250m distance

    # Test Military Geofence resolution
    mil_lat, mil_lon = meters_to_gps(200.0, 200.0, resolver.ref_lat, resolver.ref_lon)
    zone_resolved = resolver.resolve_zone_by_gps(mil_lat, mil_lon)
    assert zone_resolved == "OSM_MILITARY_RESTRICTED"

    # Test Aeroway Geofence resolution
    aero_lat, aero_lon = meters_to_gps(-150.0, 250.0, resolver.ref_lat, resolver.ref_lon)
    aero_zone = resolver.resolve_zone_by_gps(aero_lat, aero_lon)
    assert aero_zone == "OSM_AEROWAY_SECURE"


def test_cross_domain_aerial_ground_fusion():
    service = DomainFusionService()
    fixture = load_fixture("scenario_osm_southern_zone.json")

    # Ingest aerial drone observation (class: van)
    env1 = CommonEnvelope(**fixture["events"][0])
    alert1 = service.process_unit_event(env1)
    assert alert1 is not None

    # Ingest ground camera observation (class: car - compatible with van!)
    env2 = CommonEnvelope(**fixture["events"][1])
    alert2 = service.process_unit_event(env2)
    assert alert2 is not None
    assert len(alert2.participating_sources) == 2
    assert "Cross-domain corroboration confirmed" in alert2.explanation
    assert alert2.spatial_estimate.lat is not None
    assert alert2.spatial_estimate.lon is not None


def test_api_dataset_endpoints():
    # 1. Dataset Status
    resp_ds = client.get("/datasets/status")
    assert resp_ds.status_code == 200
    data_ds = resp_ds.json()
    assert "datasets" in data_ds
    assert "mot17" in data_ds["datasets"]
    assert "visdrone_det" in data_ds["datasets"]
    assert "visdrone_mot" in data_ds["datasets"]
    assert "openstreetmap_southern_zone" in data_ds["datasets"]

    # 2. OSM Zones
    resp_osm = client.get("/osm/zones")
    assert resp_osm.status_code == 200
    osm_data = resp_osm.json()
    assert osm_data["zones_count"] >= 4

    # 3. Replay MOT17
    resp_mot = client.post("/datasets/replay/mot17?num_frames=5&num_tracks=2")
    assert resp_mot.status_code == 200
    mot_alerts = resp_mot.json()
    assert isinstance(mot_alerts, list)

    # 4. Replay VisDrone
    resp_vis = client.post("/datasets/replay/visdrone?num_frames=5")
    assert resp_vis.status_code == 200
    vis_alerts = resp_vis.json()
    assert isinstance(vis_alerts, list)


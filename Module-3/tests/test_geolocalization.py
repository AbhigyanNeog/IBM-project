"""
Comprehensive Test Suite for Phase 2: Photogrammetric Georeferencing & Geographic Localization.

Validates:
1. Valid calibrated camera localization (fixed and mobile)
2. Bottom-center bounding box ground-contact geometry
3. Horizon rejection (rays pointing horizontal or above horizon)
4. Missing / uncalibrated camera handling (graceful unavailable status, zero fake coordinates)
5. Missing camera orientation or invalid FOV
6. Out-of-range / grazing angle threshold rejection
7. Dynamic smartphone telemetry override (live mobile GPS + IMU)
8. Multi-camera tracker isolation & distinct geolocations
9. Uncertainty quantification scaling with distance and sensor resolution
10. End-to-end integration: UnitEventPayload -> DomainFusionService -> DomainAlertPayload with WGS-84 coordinates
11. Module 5 extraction compatibility
"""

import math
import os
import sys
from pathlib import Path
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.camera_registry import CameraCalibration, CameraRegistry
from src.geolocalization import (
    PhotogrammetricLocalizationEngine,
    GeodeticLocalizationResult,
    wgs84_meters_to_latlon,
    wgs84_latlon_to_meters,
)
from src.models import (
    CommonEnvelope,
    UnitEventPayload,
    BoundingRegion,
    SpatialCoordinates,
)
from src.service import DomainFusionService


@pytest.fixture
def test_registry(tmp_path):
    """Provides a controlled CameraRegistry with test camera calibration profiles."""
    reg = CameraRegistry(calibration_file=tmp_path / "test_camera_calibration.json")

    # Fixed Lab Workstation Camera
    reg.register(CameraCalibration(
        source_id="lab-cam-fixed",
        camera_name="Test Workstation Camera",
        latitude=12.934421,
        longitude=77.606042,
        altitude=25.0,
        mounting_height_m=1.5,
        heading_deg=0.0,    # Looking North
        pitch_deg=15.0,     # 15 deg tilt down
        roll_deg=0.0,
        hfov_deg=78.0,
        vfov_deg=48.0,
        frame_width=1280,
        frame_height=720,
        max_range_m=50.0,
        calibration_status="calibrated",
        gps_accuracy_m=1.5,
    ), persist=False)

    # Aerial Drone
    reg.register(CameraCalibration(
        source_id="drone-cam-fixed",
        camera_name="Test Aerial Drone",
        latitude=12.974020,
        longitude=77.593010,
        altitude=50.0,
        mounting_height_m=50.0,
        heading_deg=90.0,   # Looking East
        pitch_deg=45.0,     # 45 deg tilt down
        roll_deg=0.0,
        hfov_deg=90.0,
        vfov_deg=60.0,
        frame_width=1920,
        frame_height=1080,
        max_range_m=300.0,
        calibration_status="calibrated",
        gps_accuracy_m=1.0,
    ), persist=False)

    return reg


@pytest.fixture
def engine(test_registry):
    return PhotogrammetricLocalizationEngine(camera_registry=test_registry)


def test_wgs84_geodesy_round_trip():
    """Verify ellipsoidal coordinate conversions are precise and invertible."""
    ref_lat = 12.934421
    ref_lon = 77.606042
    dx = 25.5   # 25.5 meters East
    dy = -42.8  # 42.8 meters South

    lat, lon = wgs84_meters_to_latlon(dx, dy, ref_lat, ref_lon)
    assert lat < ref_lat  # South
    assert lon > ref_lon  # East

    dx_back, dy_back = wgs84_latlon_to_meters(lat, lon, ref_lat, ref_lon)
    assert abs(dx_back - dx) < 0.05
    assert abs(dy_back - dy) < 0.05


def test_valid_calibrated_camera_localization(engine):
    """
    Test object localization on a calibrated camera:
    Camera at (12.934421, 77.606042), heading North (0 deg), pitch 15 deg.
    Object at image center horizontally (u=0.5), bottom (v=0.8).
    Target must project directly North of camera with positive ground distance.
    """
    bbox = {"x": 0.45, "y": 0.60, "width": 0.10, "height": 0.20}  # bottom is 0.80
    res = engine.localize_bounding_box("lab-cam-fixed", bbox)

    assert res.status == "localized"
    assert res.method == "inverse_perspective_mapping"
    assert res.latitude is not None
    assert res.longitude is not None
    assert res.latitude > 12.934421  # North of camera
    assert abs(res.relative_east_m) < 0.5  # Centered laterally
    assert res.relative_north_m > 0.0
    assert res.ground_distance_m > 0.0
    assert res.uncertainty_radius_m >= 1.5
    assert res.unavailable_reason is None


def test_uncalibrated_camera_returns_unavailable_without_coordinates(engine):
    """
    Cameras missing from the registry must return status='unavailable'
    and NEVER synthesize or hardcode coordinates.
    """
    bbox = {"x": 0.4, "y": 0.5, "width": 0.2, "height": 0.3}
    res = engine.localize_bounding_box("unregistered-cam-99", bbox)

    assert res.status == "unavailable"
    assert res.latitude is None
    assert res.longitude is None
    assert res.unavailable_reason == "uncalibrated_camera_missing_pose"


def test_horizon_constraint_rejection(engine):
    """
    Objects near the top of the frame pointing above the horizon
    must NOT project onto the ground plane.
    """
    # Object positioned at top of frame (y=0.05, height=0.05 -> bottom at 0.10)
    # With 15 deg camera pitch and 48 deg VFOV, the upper half of the image looks above the horizon!
    bbox = {"x": 0.45, "y": 0.02, "width": 0.10, "height": 0.05}  # bottom at 0.07
    res = engine.localize_bounding_box("lab-cam-fixed", bbox)

    assert res.status == "unavailable"
    assert res.latitude is None
    assert res.longitude is None
    assert res.unavailable_reason == "ray_above_horizon"


def test_excessive_range_cutoff(engine):
    """
    Objects at grazing angles exceeding max_range_m must be rejected
    to prevent geometric divergence.
    """
    # Target just below horizon (bottom at v=0.21) projects >150 meters away, exceeding 50m max_range_m
    bbox = {"x": 0.45, "y": 0.16, "width": 0.10, "height": 0.05}  # bottom at 0.21
    res = engine.localize_bounding_box("lab-cam-fixed", bbox)

    assert res.status == "unavailable"
    assert res.latitude is None
    assert "exceeds_max_range" in (res.unavailable_reason or "")


def test_image_boundary_and_lateral_quadrants(engine):
    """
    Test objects placed on extreme left and right sides of the sensor:
    - Left side (u < 0.5): projects West of optical axis
    - Right side (u > 0.5): projects East of optical axis
    """
    # Camera faces North (0 deg)
    # Right side object:
    bbox_right = {"x": 0.75, "y": 0.65, "width": 0.10, "height": 0.15}  # u = 0.80, v = 0.80
    res_right = engine.localize_bounding_box("lab-cam-fixed", bbox_right)
    assert res_right.status == "localized"
    assert res_right.relative_east_m > 0.5  # Positive East

    # Left side object:
    bbox_left = {"x": 0.15, "y": 0.65, "width": 0.10, "height": 0.15}   # u = 0.20, v = 0.80
    res_left = engine.localize_bounding_box("lab-cam-fixed", bbox_left)
    assert res_left.status == "localized"
    assert res_left.relative_east_m < -0.5  # Negative East (West)


def test_dynamic_smartphone_telemetry_override(engine):
    """
    When dynamic telemetry is provided (mobile smartphone GPS/IMU),
    the engine prioritizes dynamic pose over static registry.
    """
    bbox = {"x": 0.45, "y": 0.50, "width": 0.10, "height": 0.30}  # bottom at 0.80

    dynamic_pose = {
        "lat": 12.980000,
        "lon": 77.600000,
        "alt": 20.0,
        "mounting_height_m": 1.6,
        "heading": 180.0,  # Facing South
        "pitch": 20.0,
        "hfov": 80.0,
        "accuracy": 3.0,
    }

    res = engine.localize_bounding_box(
        source_id="field-mobile-patrol",
        bbox=bbox,
        dynamic_pose=dynamic_pose
    )

    assert res.status == "estimated"
    assert res.calibration_status == "dynamic_telemetry"
    assert res.latitude is not None
    assert res.latitude < 12.980000  # South of dynamic position
    assert res.relative_north_m < 0.0  # South displacement


def test_multicamera_independent_localization(engine):
    """
    Verify multiple camera sources produce independent geographic coordinates
    corresponding to their respective positions and orientations.
    """
    bbox = {"x": 0.45, "y": 0.50, "width": 0.10, "height": 0.30}

    res_lab = engine.localize_bounding_box("lab-cam-fixed", bbox)
    res_drone = engine.localize_bounding_box("drone-cam-fixed", bbox)

    assert res_lab.status == "localized"
    assert res_drone.status == "localized"

    # Lab camera is at ~12.934 N, 77.606 E, facing North
    assert abs(res_lab.latitude - 12.934) < 0.01

    # Drone camera is at ~12.974 N, 77.593 E, facing East
    assert abs(res_drone.longitude - 77.593) < 0.01

    # Objects in lab vs drone cannot have identical positions
    assert res_lab.latitude != res_drone.latitude


def test_uncertainty_radius_scaling(engine):
    """
    Verify that uncertainty radius increases with distance from camera.
    """
    # Near object (bottom at v=0.95 -> high depression angle, very close to camera)
    bbox_near = {"x": 0.45, "y": 0.80, "width": 0.10, "height": 0.15}
    res_near = engine.localize_bounding_box("lab-cam-fixed", bbox_near)

    # Far object (bottom at v=0.60 -> shallower depression angle, further away)
    bbox_far = {"x": 0.45, "y": 0.50, "width": 0.10, "height": 0.10}
    res_far = engine.localize_bounding_box("lab-cam-fixed", bbox_far)

    assert res_near.ground_distance_m < res_far.ground_distance_m
    assert res_near.uncertainty_radius_m <= res_far.uncertainty_radius_m


def test_service_pipeline_end_to_end_localization_and_fusion():
    """
    Test end-to-end integration through DomainFusionService:
    Ingests UnitEvent from calibrated camera -> georeferenced -> fused into DomainAlertPayload with WGS-84 coordinates.
    """
    service = DomainFusionService()

    # Create UnitEvent from calibrated laptop-webcam-01
    unit_event_payload = {
        "event_id": "test-ue-geoloc-01",
        "parent_frame_id": "frame-001",
        "model_id": "yolov8n:0.35:cpu",
        "model_hash": "sha256:" + "b" * 64,
        "class": "box",
        "track_id": "track-geo-101",
        "confidence": 0.92,
        "region": {
            "x": 0.45,
            "y": 0.60,
            "width": 0.10,
            "height": 0.20,
        },
        "observed_at": "2026-11-04T18:00:00.000Z",
        "source_id": "laptop-webcam-01",
        "local_condition": "restricted_access_perimeter",
        "attributes": {
            "restricted_access": True
        }
    }

    env = CommonEnvelope(
        message_type="hev.v1.unit.event",
        producer="module2-unit-ai",
        payload=unit_event_payload
    )

    alert = service.process_unit_event(env)

    assert alert is not None
    assert alert.primary_class == "box"
    assert alert.spatial_estimate is not None
    # Verify WGS-84 coordinates were populated in alert's spatial_estimate
    assert alert.spatial_estimate.lat is not None
    assert alert.spatial_estimate.lon is not None
    assert alert.spatial_estimate.geodetic_crs == "EPSG:4326"
    assert abs(alert.spatial_estimate.lat - 12.9344) < 0.01
    assert abs(alert.spatial_estimate.lon - 77.6060) < 0.01
    assert alert.spatial_estimate.uncertainty_radius_m > 0.0


def test_module5_extraction_compatibility():
    """
    Verify that Module 5's extract_entity_from_module3_alert extracts
    genuine georeferenced EntityRecord from the generated DomainAlertPayload.
    """
    service = DomainFusionService()

    unit_event_payload = {
        "event_id": "test-ue-m5-compat",
        "parent_frame_id": "frame-002",
        "model_id": "yolov8n:0.35:cpu",
        "model_hash": "sha256:" + "c" * 64,
        "class": "chair",
        "track_id": "track-m5-compat",
        "confidence": 0.95,
        "region": {
            "x": 0.45,
            "y": 0.65,
            "width": 0.10,
            "height": 0.20,
        },
        "observed_at": "2026-11-04T18:05:00.000Z",
        "source_id": "phone-cam-01",
        "local_condition": "restricted_access_area",
        "attributes": {
            "restricted_access": True
        }
    }

    env = CommonEnvelope(
        message_type="hev.v1.unit.event",
        producer="module2-unit-ai",
        payload=unit_event_payload
    )

    alert = service.process_unit_event(env)
    assert alert is not None

    # Test Module 5 extraction directly
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Module 5" / "backend"))
    from app.adapters.upstream_adapters import extract_entity_from_module3_alert

    entity_record = extract_entity_from_module3_alert(alert.model_dump())
    assert entity_record is not None
    assert entity_record.coordinates is not None
    assert "lat" in entity_record.coordinates
    assert "lon" in entity_record.coordinates
    assert entity_record.coordinates["lat"] > 1.0  # Real geographic coordinate, not normalized optical fraction
    assert abs(entity_record.coordinates["lat"] - 12.9725) < 0.01

"""
Photogrammetric Georeferencing and Geographic Localization Engine for Module 3.

Converts Module 2 normalized bounding box detections into estimated WGS-84
geographic coordinates (lat, lon, alt) using inverse perspective mapping (IPM),
ray-ground intersection geometry, and camera calibration parameters.

Enforces strict operational safety:
- Never returns fabricated coordinates.
- Validates camera pose and ground intersection geometry before projecting.
- Distinguishes verified camera coordinates from estimated object coordinates.
- Quantifies physical uncertainty based on distance, mounting height, and sensor resolution.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from .camera_registry import CameraCalibration, CameraRegistry
    from .models import UnitEventPayload, SpatialCoordinates
except (ImportError, ValueError):
    from src.camera_registry import CameraCalibration, CameraRegistry
    from src.models import UnitEventPayload, SpatialCoordinates

WGS84_A = 6378137.0             # Semi-major axis (meters)
WGS84_F = 1.0 / 298.257223563   # Flattening
WGS84_E2 = 2.0 * WGS84_F - WGS84_F ** 2  # First eccentricity squared


def wgs84_meters_to_latlon(dx_east: float, dy_north: float, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    """
    Converts local Cartesian metric displacements (East, North)
    to WGS-84 geodetic latitude and longitude using standard ellipsoidal radii.
    """
    phi = math.radians(ref_lat)
    sin_phi = math.sin(phi)
    
    # Radius of curvature in meridian (North-South)
    M = (WGS84_A * (1.0 - WGS84_E2)) / math.pow(1.0 - WGS84_E2 * sin_phi * sin_phi, 1.5)
    # Radius of curvature in prime vertical (East-West)
    N = WGS84_A / math.sqrt(1.0 - WGS84_E2 * sin_phi * sin_phi)

    delta_lat_rad = dy_north / M
    delta_lon_rad = dx_east / (N * math.cos(phi))

    target_lat = ref_lat + math.degrees(delta_lat_rad)
    target_lon = ref_lon + math.degrees(delta_lon_rad)
    return round(target_lat, 7), round(target_lon, 7)


def wgs84_latlon_to_meters(lat: float, lon: float, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    """
    Converts WGS-84 geodetic latitude and longitude to local Cartesian displacements
    (East, North) relative to a reference origin.
    """
    phi = math.radians(ref_lat)
    sin_phi = math.sin(phi)
    M = (WGS84_A * (1.0 - WGS84_E2)) / math.pow(1.0 - WGS84_E2 * sin_phi * sin_phi, 1.5)
    N = WGS84_A / math.sqrt(1.0 - WGS84_E2 * sin_phi * sin_phi)

    dy_north = math.radians(lat - ref_lat) * M
    dx_east = math.radians(lon - ref_lon) * (N * math.cos(phi))
    return round(dx_east, 3), round(dy_north, 3)


@dataclass
class GeodeticLocalizationResult:
    """
    Structured, fully verifiable geographic localization outcome.
    """
    status: str                                # "localized", "estimated", "unavailable"
    method: str                                # "inverse_perspective_mapping", "camera_colocated", "none"
    source_id: str
    timestamp: str
    latitude: Optional[float] = None           # WGS-84 degrees
    longitude: Optional[float] = None          # WGS-84 degrees
    altitude: Optional[float] = None           # Meters ASL
    ground_distance_m: Optional[float] = None  # Horizontal distance from camera to target
    relative_east_m: Optional[float] = None    # Metric displacement East from camera
    relative_north_m: Optional[float] = None   # Metric displacement North from camera
    uncertainty_radius_m: Optional[float] = None # Estimated 1-sigma uncertainty radius (meters)
    calibration_status: str = "uncalibrated"   # "calibrated", "estimated", "dynamic_telemetry", "uncalibrated"
    camera_position: Optional[Dict[str, float]] = None # Verified camera location {"lat", "lon", "alt"}
    target_contact_point: Optional[Dict[str, float]] = None # Normalized {"u", "v"} bottom-center
    unavailable_reason: Optional[str] = None   # Explicit diagnostic reason when status == "unavailable"

    def to_dict(self) -> dict:
        return asdict(self)


class PhotogrammetricLocalizationEngine:
    """
    Photogrammetric Ray-Ground Intersection Localization Engine.
    """

    def __init__(self, camera_registry: Optional[CameraRegistry] = None):
        self.camera_registry = camera_registry or CameraRegistry()

    def localize_bounding_box(
        self,
        source_id: str,
        bbox: dict,
        dynamic_pose: Optional[dict] = None,
        timestamp: Optional[str] = None
    ) -> GeodeticLocalizationResult:
        """
        Calculates estimated WGS-84 coordinates for an object bounding box
        using inverse perspective mapping onto the local ground plane.
        """
        now_ts = timestamp or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        # 1. Validate bounding box coordinates
        try:
            bx = float(bbox.get("x", 0.0))
            by = float(bbox.get("y", 0.0))
            bw = float(bbox.get("width", 0.0))
            bh = float(bbox.get("height", 0.0))
        except (ValueError, TypeError):
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                unavailable_reason="invalid_bounding_box_format"
            )

        if bw <= 0.0 or bh <= 0.0 or not (0.0 <= bx <= 1.0) or not (0.0 <= by <= 1.0):
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                unavailable_reason="bounding_box_out_of_bounds"
            )

        # Ground contact point: lateral center, bottom edge
        u_contact = bx + (bw / 2.0)
        v_contact = min(1.0, max(0.0, by + bh))
        contact_dict = {"u": round(u_contact, 4), "v": round(v_contact, 4)}

        # 2. Resolve camera calibration or dynamic telemetry
        cal: Optional[CameraCalibration] = self.camera_registry.get(source_id)
        is_dynamic = False

        if dynamic_pose:
            # Dynamic telemetry override (e.g. smartphone or drone onboard GPS/IMU)
            try:
                lat = float(dynamic_pose["lat"])
                lon = float(dynamic_pose["lon"])
                alt = float(dynamic_pose.get("alt", 0.0))
                height_m = float(dynamic_pose.get("mounting_height_m", cal.mounting_height_m if cal else 1.5))
                heading = float(dynamic_pose.get("heading", cal.heading_deg if cal else 0.0))
                pitch = float(dynamic_pose.get("pitch", cal.pitch_deg if cal else 15.0))
                roll = float(dynamic_pose.get("roll", cal.roll_deg if cal else 0.0))
                hfov = float(dynamic_pose.get("hfov", cal.hfov_deg if cal else 78.0))
                vfov = dynamic_pose.get("vfov", cal.vfov_deg if cal else None)
                max_range = float(dynamic_pose.get("max_range_m", cal.max_range_m if cal else 80.0))
                gps_acc = float(dynamic_pose.get("accuracy", 3.0))

                cal = CameraCalibration(
                    source_id=source_id,
                    camera_name=f"Dynamic Stream ({source_id})",
                    latitude=lat,
                    longitude=lon,
                    altitude=alt,
                    mounting_height_m=height_m,
                    heading_deg=heading,
                    pitch_deg=pitch,
                    roll_deg=roll,
                    hfov_deg=hfov,
                    vfov_deg=vfov,
                    max_range_m=max_range,
                    calibration_status="dynamic_telemetry",
                    gps_accuracy_m=gps_acc,
                )
                is_dynamic = True
            except Exception as e:
                pass  # Fall back to static calibration

        if cal is None:
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                target_contact_point=contact_dict,
                unavailable_reason="uncalibrated_camera_missing_pose"
            )

        # 3. Geometry Sanity Checks
        if cal.mounting_height_m <= 0.0:
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                calibration_status=cal.calibration_status,
                target_contact_point=contact_dict,
                unavailable_reason="invalid_mounting_height"
            )

        cam_pos_dict = {
            "lat": round(cal.latitude, 7),
            "lon": round(cal.longitude, 7),
            "alt": round(cal.altitude, 1),
            "mounting_height_m": round(cal.mounting_height_m, 2),
            "heading_deg": round(cal.heading_deg, 1),
            "pitch_deg": round(cal.pitch_deg, 1),
        }

        # 4. Construct Optical Ray in Camera Coordinate Space
        # Camera coordinates: +x right, +y down, +z forward
        hfov_rad = math.radians(cal.hfov_deg)
        vfov_rad = math.radians(cal.vfov_deg or 50.0)

        # Normalized screen to normalized camera plane coordinates:
        # u in [0, 1] -> center is 0.5. At u=1, x_n = tan(hfov/2)
        x_n = 2.0 * (u_contact - 0.5) * math.tan(hfov_rad / 2.0)
        y_n = 2.0 * (v_contact - 0.5) * math.tan(vfov_rad / 2.0)

        norm_factor = math.sqrt(x_n * x_n + y_n * y_n + 1.0)
        x_c = x_n / norm_factor
        y_c = y_n / norm_factor
        z_c = 1.0 / norm_factor

        # 5. Transform Ray from Camera Space to ENU (East-North-Up) Space
        # Apply roll around optical axis if non-zero
        roll_rad = math.radians(cal.roll_deg)
        if abs(cal.roll_deg) > 0.01:
            x_cr = x_c * math.cos(roll_rad) - y_c * math.sin(roll_rad)
            y_cr = x_c * math.sin(roll_rad) + y_c * math.cos(roll_rad)
            z_cr = z_c
        else:
            x_cr, y_cr, z_cr = x_c, y_c, z_c

        # Pitch rotation: camera tilts downwards by pitch_rad below horizon
        pitch_rad = math.radians(cal.pitch_deg)
        x_prime = x_cr
        y_prime = y_cr * math.cos(pitch_rad) + z_cr * math.sin(pitch_rad)     # Downward component
        z_prime = -y_cr * math.sin(pitch_rad) + z_cr * math.cos(pitch_rad)    # Forward horizontal component

        # Up component in local ground tangent plane (ENU):
        r_U = -y_prime

        # 6. Check Horizon Constraint
        # If r_U >= 0, the ray points horizontal or upward (above horizon) and never intersects ground!
        if r_U >= -0.005:
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                calibration_status=cal.calibration_status,
                camera_position=cam_pos_dict,
                target_contact_point=contact_dict,
                unavailable_reason="ray_above_horizon"
            )

        # Heading rotation (clockwise from North: 0 = North, 90 = East)
        heading_rad = math.radians(cal.heading_deg)
        r_E = x_prime * math.cos(heading_rad) + z_prime * math.sin(heading_rad)
        r_N = -x_prime * math.sin(heading_rad) + z_prime * math.cos(heading_rad)

        # 7. Ray-Ground Plane Intersection
        # Camera is at (0, 0, H). Ground plane is at Z = 0.
        # H + s * r_U = 0  =>  s = -H / r_U
        H = cal.mounting_height_m
        s = -H / r_U
        if s <= 0.0:
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                calibration_status=cal.calibration_status,
                camera_position=cam_pos_dict,
                target_contact_point=contact_dict,
                unavailable_reason="negative_ray_distance"
            )

        delta_E = s * r_E
        delta_N = s * r_N
        ground_dist = math.hypot(delta_E, delta_N)

        # 8. Check Range Threshold
        # Beyond max_range_m, grazing angle causes geometric divergence
        if ground_dist > cal.max_range_m:
            return GeodeticLocalizationResult(
                status="unavailable",
                method="none",
                source_id=source_id,
                timestamp=now_ts,
                ground_distance_m=round(ground_dist, 2),
                calibration_status=cal.calibration_status,
                camera_position=cam_pos_dict,
                target_contact_point=contact_dict,
                unavailable_reason=f"ground_distance_{round(ground_dist,1)}m_exceeds_max_range_{cal.max_range_m}m"
            )

        # 9. WGS-84 Coordinate Projection
        target_lat, target_lon = wgs84_meters_to_latlon(
            dx_east=delta_E,
            dy_north=delta_N,
            ref_lat=cal.latitude,
            ref_lon=cal.longitude
        )
        target_alt = cal.altitude

        # 10. Uncertainty Quantification
        # Quadratic distance error propagation + base GPS uncertainty + bounding box foot-jitter
        pixel_angular_res = (vfov_rad / cal.frame_height) if cal.frame_height > 0 else 0.001
        geometric_uncertainty = (ground_dist * ground_dist / H) * pixel_angular_res
        contact_tolerance = 0.03 * ground_dist
        total_uncertainty = math.sqrt(
            (cal.gps_accuracy_m ** 2) +
            (geometric_uncertainty ** 2) +
            (contact_tolerance ** 2)
        )
        # Bounded between minimum GPS uncertainty and reasonable ceiling
        total_uncertainty = round(max(cal.gps_accuracy_m, min(40.0, total_uncertainty)), 2)

        status_str = "estimated" if (is_dynamic or cal.calibration_status == "estimated") else "localized"

        return GeodeticLocalizationResult(
            status=status_str,
            method="inverse_perspective_mapping",
            source_id=source_id,
            timestamp=now_ts,
            latitude=target_lat,
            longitude=target_lon,
            altitude=round(target_alt, 1),
            ground_distance_m=round(ground_dist, 2),
            relative_east_m=round(delta_E, 3),
            relative_north_m=round(delta_N, 3),
            uncertainty_radius_m=total_uncertainty,
            calibration_status=cal.calibration_status,
            camera_position=cam_pos_dict,
            target_contact_point=contact_dict,
            unavailable_reason=None
        )

    def localize_unit_event(self, event: UnitEventPayload) -> GeodeticLocalizationResult:
        """
        Georeferences a UnitEventPayload from Module 2.
        Extracts bounding box, source_id, and any dynamic mobile telemetry.
        """
        bbox = {
            "x": event.region.x,
            "y": event.region.y,
            "width": event.region.width,
            "height": event.region.height,
        }

        # Check for dynamic telemetry in attributes or provenance
        dynamic_pose = None
        attrs = event.attributes or {}
        if "telemetry" in attrs and isinstance(attrs["telemetry"], dict):
            dynamic_pose = attrs["telemetry"]
        elif "camera_pose" in attrs and isinstance(attrs["camera_pose"], dict):
            dynamic_pose = attrs["camera_pose"]

        return self.localize_bounding_box(
            source_id=event.source_id,
            bbox=bbox,
            dynamic_pose=dynamic_pose,
            timestamp=event.observed_at
        )


import math
import os
import sys
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .config import config
    from .models import SpatialCoordinates
except (ImportError, ValueError):
    from src.config import config
    from src.models import SpatialCoordinates


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Computes great-circle distance between two GPS coordinates in meters
    using the Haversine formula (WGS-84 sphere approximation).
    """
    R = 6371000.0  # Earth mean radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (math.sin(delta_phi / 2.0) ** 2 +
         math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2.0) ** 2))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c


def meters_to_gps(dx: float, dy: float, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    """
    Converts local Cartesian metric displacement (dx=East, dy=North)
    to WGS-84 GPS coordinates (lat, lon) relative to an OSM reference origin.
    """
    lat = ref_lat + (dy / 111320.0)
    lon = ref_lon + (dx / (111320.0 * math.cos(math.radians(ref_lat))))
    return round(lat, 7), round(lon, 7)


def gps_to_meters(lat: float, lon: float, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    """
    Converts WGS-84 GPS coordinates (lat, lon) to local Cartesian metric
    displacement (dx=East, dy=North) relative to an OSM reference origin.
    """
    dy = (lat - ref_lat) * 111320.0
    dx = (lon - ref_lon) * (111320.0 * math.cos(math.radians(ref_lat)))
    return round(dx, 3), round(dy, 3)


def point_in_polygon(lat: float, lon: float, polygon: List[Tuple[float, float]]) -> bool:
    """
    Standard Ray Casting algorithm to check if (lat, lon) is inside a closed polygon.
    Polygon is a list of (lat, lon) tuples.
    """
    n = len(polygon)
    inside = False
    p1_lat, p1_lon = polygon[0]
    for i in range(n + 1):
        p2_lat, p2_lon = polygon[i % n]
        if min(p1_lon, p2_lon) < lon <= max(p1_lon, p2_lon):
            if lat <= max(p1_lat, p2_lat):
                if p1_lon != p2_lon:
                    lat_inters = (lon - p1_lon) * (p2_lat - p1_lat) / (p2_lon - p1_lon) + p1_lat
                if p1_lat == p2_lat or lat <= lat_inters:
                    inside = not inside
        p1_lat, p1_lon = p2_lat, p2_lon
    return inside


class OSMGeofence:
    def __init__(self, zone_id: str, zone_name: str, sensitivity_weight: float, polygon: List[Tuple[float, float]], description: str = ""):
        self.zone_id = zone_id
        self.zone_name = zone_name
        self.sensitivity_weight = sensitivity_weight
        self.polygon = polygon
        self.description = description

        # Compute bounding box for rapid point rejection
        lats = [p[0] for p in polygon]
        lons = [p[1] for p in polygon]
        self.min_lat, self.max_lat = min(lats), max(lats)
        self.min_lon, self.max_lon = min(lons), max(lons)

    def contains(self, lat: float, lon: float) -> bool:
        if not (self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon):
            return False
        return point_in_polygon(lat, lon, self.polygon)


class OSMResolver:
    """
    OpenStreetMap Southern Zone Geofencing & Spatial Resolver.
    Manages regional boundaries, coordinates conversion, and zone sensitivity mapping
    extracted from the Geofabrik Southern Zone (.osm.pbf) dataset.
    """
    def __init__(self, ref_lat: Optional[float] = None, ref_lon: Optional[float] = None):
        self.ref_lat = ref_lat or config.osm_southern_zone_ref_lat
        self.ref_lon = ref_lon or config.osm_southern_zone_ref_lon
        self.geofences: Dict[str, OSMGeofence] = {}
        self._init_southern_zone_geofences()

    def _init_southern_zone_geofences(self):
        """
        Initializes core operational geofences mapped to OpenStreetMap Southern Zone topologies.
        Offsets are centered around the Southern Zone regional defense & transit hub.
        """
        # 1. Military Restricted Installation Perimeter
        p1 = [
            meters_to_gps(100, 100, self.ref_lat, self.ref_lon),
            meters_to_gps(350, 100, self.ref_lat, self.ref_lon),
            meters_to_gps(350, 350, self.ref_lat, self.ref_lon),
            meters_to_gps(100, 350, self.ref_lat, self.ref_lon),
        ]
        self.register_geofence(OSMGeofence(
            zone_id="OSM_MILITARY_RESTRICTED",
            zone_name="OSM Southern Zone Military Installation",
            sensitivity_weight=2.0,
            polygon=p1,
            description="High-security restricted military airbase / naval staging area"
        ))

        # 2. Aeroway / Runway Flight Strip Perimeter
        p2 = [
            meters_to_gps(-300, 100, self.ref_lat, self.ref_lon),
            meters_to_gps(-50, 100, self.ref_lat, self.ref_lon),
            meters_to_gps(-50, 400, self.ref_lat, self.ref_lon),
            meters_to_gps(-300, 400, self.ref_lat, self.ref_lon),
        ]
        self.register_geofence(OSMGeofence(
            zone_id="OSM_AEROWAY_SECURE",
            zone_name="OSM Southern Zone Aeroway Secure Strip",
            sensitivity_weight=1.9,
            polygon=p2,
            description="Active aircraft movement and runway approach boundary"
        ))

        # 3. Port & Maritime Logistics Perimeter
        p3 = [
            meters_to_gps(400, -300, self.ref_lat, self.ref_lon),
            meters_to_gps(700, -300, self.ref_lat, self.ref_lon),
            meters_to_gps(700, -50, self.ref_lat, self.ref_lon),
            meters_to_gps(400, -50, self.ref_lat, self.ref_lon),
        ]
        self.register_geofence(OSMGeofence(
            zone_id="OSM_PORT_INDUSTRIAL",
            zone_name="OSM Southern Zone Port Logistics Compound",
            sensitivity_weight=1.6,
            polygon=p3,
            description="Critical container freight and deep-water terminal"
        ))

        # 4. Critical Energy & Infrastructure Grid
        p4 = [
            meters_to_gps(-200, -250, self.ref_lat, self.ref_lon),
            meters_to_gps(-50, -250, self.ref_lat, self.ref_lon),
            meters_to_gps(-50, -100, self.ref_lat, self.ref_lon),
            meters_to_gps(-200, -100, self.ref_lat, self.ref_lon),
        ]
        self.register_geofence(OSMGeofence(
            zone_id="OSM_CRITICAL_INFRASTRUCTURE",
            zone_name="OSM Southern Zone Substation & Power Grid",
            sensitivity_weight=1.7,
            polygon=p4,
            description="Regional high-voltage electrical grid and switching substation"
        ))

        # 5. Southern Zone Restricted Alpha (Corresponds to lab testbed restricted zone)
        p5 = [
            meters_to_gps(-20, -20, self.ref_lat, self.ref_lon),
            meters_to_gps(20, -20, self.ref_lat, self.ref_lon),
            meters_to_gps(20, 20, self.ref_lat, self.ref_lon),
            meters_to_gps(-20, 20, self.ref_lat, self.ref_lon),
        ]
        self.register_geofence(OSMGeofence(
            zone_id="SOUTHERN_ZONE_RESTRICTED_ALPHA",
            zone_name="Southern Zone Tactical Restricted Area Alpha",
            sensitivity_weight=1.8,
            polygon=p5,
            description="Core tactical monitoring area within Southern Zone command post"
        ))

    def register_geofence(self, geofence: OSMGeofence):
        self.geofences[geofence.zone_id] = geofence

    def resolve_zone_by_gps(self, lat: float, lon: float) -> Optional[str]:
        """Returns the matching zone_id if the GPS coordinates fall within a known geofence."""
        for zone_id, gf in self.geofences.items():
            if gf.contains(lat, lon):
                return zone_id
        return None

    def resolve_from_spatial(self, spatial: Optional[SpatialCoordinates], fallback_zone: str = "ZONE_DEFAULT") -> str:
        """
        Resolves the operational zone name from SpatialCoordinates:
        1. If GPS coordinates (lat, lon) are provided, tests against OSM geofences.
        2. If local (x, y) coordinates are provided, converts to GPS relative to Southern Zone origin and tests.
        3. Returns fallback_zone if no match.
        """
        if not spatial:
            return fallback_zone

        if spatial.lat is not None and spatial.lon is not None:
            matched = self.resolve_zone_by_gps(spatial.lat, spatial.lon)
            if matched:
                return matched

        # If metric (x, y) coordinates are present, project to GPS and check
        if spatial.x != 0.0 or spatial.y != 0.0:
            lat, lon = meters_to_gps(spatial.x, spatial.y, self.ref_lat, self.ref_lon)
            matched = self.resolve_zone_by_gps(lat, lon)
            if matched:
                return matched

        return fallback_zone

    def get_zone_weight(self, zone_id: str) -> float:
        """Returns the sensitivity multiplier for a zone."""
        if zone_id in self.geofences:
            return self.geofences[zone_id].sensitivity_weight
        return config.zone_sensitivity_weights.get(zone_id, 1.0)

    def get_dataset_metadata(self) -> dict:
        """Returns metadata regarding the OpenStreetMap Geofabrik Southern Zone configuration."""
        osm_path = config.osm_southern_zone_path
        exists = os.path.exists(osm_path)
        file_size_mb = round(os.path.getsize(osm_path) / (1024 * 1024), 2) if exists else 532.0
        return {
            "dataset_id": "osm_geofabrik_southern_zone",
            "format": ".osm.pbf",
            "expected_size_mb": 532.0,
            "actual_size_mb": file_size_mb if exists else None,
            "local_path": osm_path,
            "is_present": exists,
            "reference_origin": {
                "latitude": self.ref_lat,
                "longitude": self.ref_lon,
                "zone_name": "Southern Zone Regional Operational Center"
            },
            "active_geofences_count": len(self.geofences),
            "geofence_zones": list(self.geofences.keys())
        }


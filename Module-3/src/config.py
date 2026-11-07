import os
from pydantic import BaseModel


class AppConfig(BaseModel):
    # Service Information
    service_id: str = "services/domain-fusion"
    version: str = "1.0.0"
    api_host: str = os.getenv("FUSION_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("FUSION_PORT", "8003"))

    # NATS Integration Configuration
    nats_url: str = os.getenv("NATS_URL", "nats://localhost:4222")
    nats_stream: str = os.getenv("NATS_STREAM", "HEV_EVENTS")
    unit_event_subject: str = "hev.v1.unit.event"
    source_health_subject: str = "hev.v1.source.health"
    domain_alert_subject: str = "hev.v1.domain.alert"
    service_health_subject: str = "hev.v1.service.health"

    # Spatiotemporal Entity Matching Thresholds
    time_window_seconds: float = float(os.getenv("TIME_WINDOW_SECONDS", "3.0"))
    spatial_overlap_iou_threshold: float = float(os.getenv("SPATIAL_IOU_THRESHOLD", "0.20"))
    spatial_distance_threshold_m: float = float(os.getenv("SPATIAL_DIST_THRESHOLD_M", "1.5"))

    # Evidence Fusion Parameters
    freshness_half_life_seconds: float = float(os.getenv("FRESHNESS_HALF_LIFE_SEC", "15.0"))
    contradiction_penalty_factor: float = float(os.getenv("CONTRADICTION_PENALTY", "0.45"))
    min_confidence_to_alert: float = float(os.getenv("MIN_CONFIDENCE_TO_ALERT", "0.35"))

    # Alert Expiry & Lifecycle (default: 3600s / 1 hour for operational review)
    alert_ttl_seconds: float = float(os.getenv("ALERT_TTL_SECONDS", "3600.0"))
    stale_source_timeout_seconds: float = float(os.getenv("STALE_SOURCE_TIMEOUT_SEC", "10.0"))

    # Stage 1 & 2: Kinematic Shadow-Mode Anomaly Pipeline Configuration (Disabled by default)
    enable_shadow_anomaly_fusion: bool = os.getenv("ENABLE_SHADOW_ANOMALY_FUSION", "0").lower() in ("1", "true", "yes")
    shadow_temporal_drift_seconds: float = float(os.getenv("SHADOW_TEMPORAL_DRIFT_SEC", "5.0"))
    shadow_log_concise: bool = os.getenv("SHADOW_LOG_CONCISE", "1").lower() in ("1", "true", "yes")

    # Class-Specific Baseline Threat Priors (0.0 to 1.0)
    # Calibrated across VisDrone-DET/MOT, MOT17, and Lab Surveillance objects
    class_threat_priors: dict = {
        # High-threat tactical objects / suspicious luggage
        "backpack": 0.85,
        "bag": 0.80,
        "suitcase": 0.90,
        "box": 0.65,
        "crate": 0.60,
        "bottle": 0.30,
        "cell phone": 0.40,
        "chair": 0.15,

        # VisDrone & MOT17 Vehicle & Pedestrian Classes
        "pedestrian": 0.35,
        "person": 0.10,
        "people": 0.35,
        "bicycle": 0.45,
        "bike": 0.45,
        "car": 0.65,
        "van": 0.75,
        "truck": 0.85,
        "tricycle": 0.50,
        "awning-tricycle": 0.50,
        "bus": 0.75,
        "motor": 0.60,
        "motorcycle": 0.60,
        "motorbike": 0.60,
        "person on bike": 0.45,
        "static person": 0.40,
        "non motorized vehicle": 0.40,
        "distractor": 0.20,
        "occluder": 0.10,

        "default": 0.40
    }

    # VisDrone Class Taxonomy Mapping (Classes 1..10)
    visdrone_classes: dict = {
        1: "pedestrian",
        2: "people",
        3: "bicycle",
        4: "car",
        5: "van",
        6: "truck",
        7: "tricycle",
        8: "awning-tricycle",
        9: "bus",
        10: "motor"
    }

    # MOT17 Class Taxonomy Mapping (Classes 1..12)
    mot17_classes: dict = {
        1: "pedestrian",
        2: "person on bike",
        3: "car",
        4: "bicycle",
        5: "motorbike",
        6: "non motorized vehicle",
        7: "static person",
        8: "distractor",
        9: "occluder",
        10: "occluder on ground",
        11: "occluder full",
        12: "reflection"
    }

    # OpenStreetMap Southern Zone Geofences & Sensitivity Multipliers (0.5 to 2.5)
    zone_sensitivity_weights: dict = {
        # Core facility and testbed zones
        "RESTRICTED_ZONE_ALPHA": 1.8,
        "PERIMETER_ENTRY_BETA": 1.5,
        "CENTRAL_LAB_ZONE": 1.2,
        "TABLETOP_TESTBED_1": 1.0,
        "TABLETOP_TESTBED_2": 1.0,
        "COMMON_CORRIDOR": 0.8,
        "ZONE_DEFAULT": 1.0,

        # OpenStreetMap Geofabrik Southern Zone Spatial Layers
        "OSM_MILITARY_RESTRICTED": 2.0,
        "OSM_AEROWAY_SECURE": 1.9,
        "OSM_GOVERNMENT_RESTRICTED": 1.8,
        "OSM_PORT_INDUSTRIAL": 1.6,
        "OSM_CRITICAL_INFRASTRUCTURE": 1.7,
        "OSM_HIGHWAY_CORRIDOR": 1.1,
        "OSM_PEDESTRIAN_ZONE": 1.0,
        "OSM_RESIDENTIAL_COMMERCIAL": 0.9,
        "SOUTHERN_ZONE_RESTRICTED_ALPHA": 1.8,
        "SOUTHERN_ZONE_PERIMETER_BETA": 1.5,
        "SOUTHERN_ZONE_CORRIDOR": 1.0
    }

    # OpenStreetMap Southern Zone Geospatial Geodetic Parameters (WGS-84)
    # Reference anchor: Southern Zone Regional Operational Center (e.g. Bangalore/Chennai area)
    osm_southern_zone_ref_lat: float = float(os.getenv("OSM_SZ_REF_LAT", "12.9716"))
    osm_southern_zone_ref_lon: float = float(os.getenv("OSM_SZ_REF_LON", "77.5946"))
    osm_gps_distance_threshold_m: float = float(os.getenv("OSM_GPS_DIST_THRESHOLD_M", "5.0"))

    # Air-Gapped Dataset Storage Paths
    mot17_path: str = os.getenv("MOT17_PATH", "datasets/raw/MOT17")
    mot17_labels_path: str = os.getenv("MOT17_LABELS_PATH", "datasets/raw/MOT17Labels")
    visdrone_det_path: str = os.getenv("VISDRONE_DET_PATH", "datasets/raw/VisDrone-DET")
    visdrone_mot_path: str = os.getenv("VISDRONE_MOT_PATH", "datasets/raw/VisDrone-MOT")
    osm_southern_zone_path: str = os.getenv("OSM_SOUTHERN_ZONE_PATH", "datasets/raw/osm/southern-zone.osm.pbf")


config = AppConfig()

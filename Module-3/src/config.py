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

    # Alert Expiry & Lifecycle
    alert_ttl_seconds: float = float(os.getenv("ALERT_TTL_SECONDS", "30.0"))
    stale_source_timeout_seconds: float = float(os.getenv("STALE_SOURCE_TIMEOUT_SEC", "10.0"))

    # Class-Specific Baseline Threat Priors (0.0 to 1.0)
    class_threat_priors: dict = {
        "backpack": 0.85,
        "bag": 0.80,
        "suitcase": 0.90,
        "box": 0.65,
        "crate": 0.60,
        "bottle": 0.30,
        "cell phone": 0.40,
        "chair": 0.15,
        "person": 0.10,
        "default": 0.40
    }

    # Zone Sensitivity Weights (Multiplier from 0.5 to 2.0)
    zone_sensitivity_weights: dict = {
        "RESTRICTED_ZONE_ALPHA": 1.8,
        "PERIMETER_ENTRY_BETA": 1.5,
        "CENTRAL_LAB_ZONE": 1.2,
        "TABLETOP_TESTBED_1": 1.0,
        "TABLETOP_TESTBED_2": 1.0,
        "COMMON_CORRIDOR": 0.8,
        "ZONE_DEFAULT": 1.0
    }


config = AppConfig()

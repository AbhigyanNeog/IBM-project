import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4
from pydantic import BaseModel, Field, ConfigDict


class HealthState(str, Enum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    DISCONNECTED = "DISCONNECTED"
    OFFLINE = "OFFLINE"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class AlertStatus(str, Enum):
    ACTIVE = "ACTIVE"
    DOWNGRADED = "DOWNGRADED"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"


class SpatialCoordinates(BaseModel):
    """
    3D spatial coordinates with optional WGS-84 geodetic GPS coordinates
    for OpenStreetMap Southern Zone alignment.
    """
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    lat: Optional[float] = None
    lon: Optional[float] = None
    alt: Optional[float] = None


class BoundingRegion(BaseModel):
    x: float
    y: float
    width: float
    height: float
    zone: Optional[str] = "ZONE_DEFAULT"
    spatial_coordinates: Optional[SpatialCoordinates] = None


class UnitEventPayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    event_id: str
    source_id: str = "camera-default"
    parent_frame_id: str
    model_id: str = "yolov8-edge"
    model_hash: str = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    class_name: str = Field(alias="class")
    track_id: str
    confidence: float = Field(ge=0.0, le=1.0)
    region: BoundingRegion
    observed_at: str
    attributes: Optional[Dict[str, Any]] = Field(default_factory=dict)


class SourceHealthPayload(BaseModel):
    event_id: str
    source_id: str
    state: HealthState
    last_seen: str
    frame_rate: float = Field(ge=0.0)
    time_offset_ms: float = 0.0
    drop_count: int = Field(ge=0, default=0)
    reason: str = "Normal operation"


class SpatialEstimate(BaseModel):
    """
    Spatial centroid estimate with uncertainty radius and optional WGS-84 GPS coordinates
    projected against OpenStreetMap Southern Zone layers.
    """
    x: float
    y: float
    z: float = 0.0
    zone: str
    uncertainty_radius_m: float = 0.5
    lat: Optional[float] = None
    lon: Optional[float] = None
    geodetic_crs: Optional[str] = "EPSG:4326"


class DomainAlertPayload(BaseModel):
    alert_id: str
    fusion_run_id: str
    primary_class: str
    zone: str
    risk_level: RiskLevel
    risk_score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_event_ids: List[str]
    contradicting_event_ids: List[str] = Field(default_factory=list)
    participating_sources: List[str]
    spatial_estimate: SpatialEstimate
    explanation: str
    missing_evidence: List[str] = Field(default_factory=list)
    evidence_hash: str
    created_at: str
    valid_until: str
    status: AlertStatus = AlertStatus.ACTIVE

    @classmethod
    def calculate_evidence_hash(cls, supporting_event_ids: List[str], contradicting_event_ids: List[str], risk_score: float, confidence: float) -> str:
        """Calculates canonical sha256 hash across sorted evidence and scores."""
        sorted_sup = sorted(supporting_event_ids)
        sorted_con = sorted(contradicting_event_ids)
        data = {
            "supporting_event_ids": sorted_sup,
            "contradicting_event_ids": sorted_con,
            "risk_score": round(risk_score, 4),
            "confidence": round(confidence, 4)
        }
        encoded = json.dumps(data, sort_keys=True).encode("utf-8")
        return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


class CommonEnvelope(BaseModel):
    message_id: str = Field(default_factory=lambda: str(uuid4()))
    message_type: str
    schema_version: str = "1.0.0"
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    producer: str = "services/domain-fusion"
    produced_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    causation_id: str = Field(default_factory=lambda: str(uuid4()))
    payload: Dict[str, Any]


class ServiceHealthDetails(BaseModel):
    active_alerts_count: int = 0
    registered_sources: List[str] = Field(default_factory=list)
    events_processed: int = 0
    uptime_seconds: float = 0.0
    fusion_engine_mode: str = "PROVENANCE_WEIGHTED"
    datasets_configured: List[str] = Field(default_factory=lambda: [
        "MOT17.zip",
        "MOT17Labels.zip",
        "VisDrone-DET",
        "VisDrone-MOT",
        "OpenStreetMap-Geofabrik-Southern-Zone"
    ])


class ServiceHealthPayload(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    service_id: str = "services/domain-fusion"
    state: str = "HEALTHY"
    version: str = "1.0.0"
    checked_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    details: ServiceHealthDetails

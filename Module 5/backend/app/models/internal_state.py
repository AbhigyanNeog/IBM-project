"""Internal canonical state models for Module 5.

These models serve as the decoupled internal representation for the State Projector
and frontend clients. They are independent of external wire formats and do not
contain dummy operational data.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class EntityStatus(str, Enum):
    """Lifecycle status of a tracked spatial entity."""
    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    INACTIVE = "INACTIVE"


class StateOperation(str, Enum):
    """Operations performed during state projection."""
    UPSERT = "UPSERT"
    DELETE = "DELETE"
    STATUS_UPDATE = "STATUS_UPDATE"


class EntityRecord(BaseModel):
    """Internal canonical entity representation."""
    entity_id: str
    entity_type: str  # e.g., 'sensor', 'track', 'target'
    source_id: Optional[str] = None
    coordinates: Optional[Dict[str, float]] = None  # e.g., {'lat': 0.0, 'lon': 0.0, 'alt': 0.0} or {'x': 0.0, 'y': 0.0}
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    status: EntityStatus = EntityStatus.ACTIVE
    last_observed_at: str
    attributes: Dict[str, Any] = Field(default_factory=dict)
    evidence_hashes: List[str] = Field(default_factory=list)


class OperationalAlert(BaseModel):
    """Internal canonical alert representation."""
    alert_id: str
    risk_level: str
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    supporting_entity_ids: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    valid_until: str
    created_at: str
    evidence_hash: Optional[str] = None
    spatial_estimate: Optional[Dict[str, Any]] = None
    attributes: Dict[str, Any] = Field(default_factory=dict)


class OperationalRecommendation(BaseModel):
    """Internal canonical recommendation representation."""
    recommendation_id: str
    alert_ids: List[str] = Field(default_factory=list)
    proposed_task: str
    rationale: str
    evidence_hash: str
    policy_version: str
    status: str
    valid_until: str
    created_at: str
    attributes: Dict[str, Any] = Field(default_factory=dict)


class StateDelta(BaseModel):
    """Discrete, ordered update transmitted to connected clients."""
    delta_id: str
    from_version: int
    to_version: int
    entity_type: str
    entity_id: str
    operation: StateOperation
    timestamp: str
    payload_hash: str
    payload: Dict[str, Any]


class StateSnapshot(BaseModel):
    """Complete, point-in-time committed operational state."""
    stream_version: int
    timestamp: str
    operational_mode: str
    entities: Dict[str, EntityRecord] = Field(default_factory=dict)
    alerts: Dict[str, OperationalAlert] = Field(default_factory=dict)
    recommendations: Dict[str, OperationalRecommendation] = Field(default_factory=dict)
    state_hash: str


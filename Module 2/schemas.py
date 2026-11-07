"""
Contract models for Module 2 (Unit AI).

These mirror the frozen v1 schemas from the Common Interface Contract:
- Common envelope: message_id, message_type, schema_version, run_id, producer,
  produced_at, correlation_id, causation_id, payload
- SourceFrame (consumed):  Module 1 -> Module 2
- UnitEvent   (produced):  Module 2 -> Modules 3, 5, 6

Until Module 6 publishes the official contracts/ package, treat this file as
your local draft of the same shapes. Keep field names identical so swapping
in the real shared schema later is a no-op.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = "1.0.0"

_SHA256_RE = re.compile(r"^(sha256:)?[0-9a-fA-F]{64}$")


def now_iso() -> str:
    """UTC ISO 8601 string ending in Z, per the spec's timestamp rule."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_id() -> str:
    return str(uuid.uuid4())


class Envelope(BaseModel):
    message_id: str = Field(default_factory=new_id)
    message_type: str
    schema_version: str = SCHEMA_VERSION
    run_id: str
    producer: str
    produced_at: str = Field(default_factory=now_iso)
    correlation_id: str = Field(default_factory=new_id)
    causation_id: str = Field(default_factory=new_id)
    payload: dict

    @field_validator("correlation_id", "causation_id", mode="before")
    @classmethod
    def _ensure_string_id(cls, v: Any) -> str:
        if v is None or not str(v).strip():
            return new_id()
        return str(v).strip()


class BoundingRegion(BaseModel):
    """Normalized [0,1] box, so it survives resizing between services."""

    x: float
    y: float
    width: float
    height: float

    @field_validator("x", "y", "width", "height")
    @classmethod
    def _fraction(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("region coordinates must be normalized to [0,1]")
        return v


# ---- Inbound: SourceFrame (produced by Module 1, consumed here) ----------

class SourceFrame(BaseModel):
    event_id: str
    source_id: str
    captured_at: str
    received_at: str
    frame_ref: str          # path/URI to the actual image the detector reads
    sequence: int
    checksum: str           # sha256:<64 hex>
    authorization_status: Literal["authorized", "unauthorized", "revoked"]
    schema_version: str = SCHEMA_VERSION

    @field_validator("checksum")
    @classmethod
    def _checksum_shape(cls, v: str) -> str:
        if not _SHA256_RE.match(v):
            raise ValueError("checksum must match sha256:<64 lowercase hex characters>")
        return v


# ---- Outbound: UnitEvent (produced by Module 2) ---------------------------

class UnitEvent(BaseModel):
    event_id: str = Field(default_factory=new_id)
    parent_frame_id: str     # == SourceFrame.event_id it was derived from
    model_id: str
    model_hash: str          # sha256:<64 hex> of the weights file
    class_: str = Field(alias="class")   # "class" is reserved in Python
    track_id: str
    confidence: float
    region: BoundingRegion
    observed_at: str = Field(default_factory=now_iso)
    schema_version: str = SCHEMA_VERSION
    local_condition: Optional[str] = None  # Configured local anomaly/ROI rule, e.g. "restricted_zone_entry"

    # Extended telemetry, tracking, and provenance metadata
    source_id: Optional[str] = None
    position: Optional[dict] = None          # e.g. {"center_x": 0.45, "center_y": 0.52}
    direction: Optional[float] = None        # Movement direction angle in degrees
    velocity: Optional[float] = None         # Estimated velocity magnitude (coords/frame or px/s)
    track_history: Optional[list] = None     # Recent spatial history points
    provenance: Optional[dict] = None        # Lineage & system provenance metadata
    attributes: Optional[dict] = Field(default_factory=dict)

    model_config = {"populate_by_name": True, "extra": "allow"}

    @field_validator("confidence")
    @classmethod
    def _prob(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("confidence must be in [0,1]")
        return v

    @field_validator("model_hash")
    @classmethod
    def _hash_shape(cls, v: str) -> str:
        if not _SHA256_RE.match(v):
            raise ValueError("model_hash must match sha256:<64 lowercase hex characters>")
        return v


# ---- Health & Monitoring: ServiceHealth (produced by all modules) --------

class ServiceHealth(BaseModel):
    event_id: str = Field(default_factory=new_id)
    service_id: str
    state: Literal["healthy", "degraded", "failing", "starting", "stopped"]
    version: str = SCHEMA_VERSION
    checked_at: str = Field(default_factory=now_iso)
    details: dict = Field(default_factory=dict)


def wrap(payload: BaseModel, message_type: str, run_id: str, producer: str,
         correlation_id: Optional[str] = None, causation_id: Optional[str] = None) -> Envelope:
    """Wrap a payload model into the common envelope for publishing."""
    corr = (
        correlation_id
        or getattr(payload, "parent_frame_id", None)
        or getattr(payload, "event_id", None)
        or new_id()
    )
    cause = (
        causation_id
        or getattr(payload, "parent_frame_id", None)
        or getattr(payload, "event_id", None)
        or new_id()
    )
    return Envelope(
        message_type=message_type,
        run_id=run_id,
        producer=producer,
        correlation_id=str(corr),
        causation_id=str(cause),
        payload=payload.model_dump(by_alias=True),
    )


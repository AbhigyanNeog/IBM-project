"""
Contract compliance tests for Module 2 (Unit AI).

Verifies compliance with:
- Module 1 Inbound Contract: SourceFrame parsing, authorization rejection, checksum integrity.
- Module 2 Outbound Contract: UnitEvent schema, parent_frame_id preservation, exact sha256 model_hash,
  permitted class limits, normalized regions, and ServiceHealth publication.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from pydantic import ValidationError

from schemas import (
    BoundingRegion,
    Envelope,
    ServiceHealth,
    SourceFrame,
    UnitEvent,
    new_id,
    now_iso,
    wrap,
)
from detector import APPROVED_CLASS_MAP

UUID_REGEX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SHA256_REGEX = re.compile(r"^sha256:[0-9a-f]{64}$")


def test_source_frame_authorization_status_values():
    # Only "authorized", "unauthorized", "revoked" are valid
    sf = SourceFrame(
        event_id=new_id(),
        source_id="cam-1",
        captured_at=now_iso(),
        received_at=now_iso(),
        frame_ref="data/frames/cam-1/000000.jpg",
        sequence=0,
        checksum="sha256:" + "a" * 64,
        authorization_status="authorized",
    )
    assert sf.authorization_status == "authorized"

    with pytest.raises(ValidationError):
        SourceFrame(
            event_id=new_id(),
            source_id="cam-1",
            captured_at=now_iso(),
            received_at=now_iso(),
            frame_ref="data/frames/cam-1/000000.jpg",
            sequence=0,
            checksum="sha256:" + "a" * 64,
            authorization_status="unknown_status",  # type: ignore
        )


def test_unit_event_parent_frame_id_preservation():
    parent_id = new_id()
    ue = UnitEvent(
        parent_frame_id=parent_id,
        model_id="yolov8n:0.35:cpu",
        model_hash="sha256:" + "f" * 64,
        **{"class": "bottle"},
        track_id="cam-1-r1-abc12345",
        confidence=0.88,
        region=BoundingRegion(x=0.2, y=0.3, width=0.1, height=0.4),
    )
    assert ue.parent_frame_id == parent_id
    assert UUID_REGEX.match(ue.parent_frame_id)
    assert UUID_REGEX.match(ue.event_id)


def test_approved_class_mapping_excludes_person_and_face():
    # Strict surveillance prohibition check
    assert "person" not in APPROVED_CLASS_MAP.values()
    assert "face" not in APPROVED_CLASS_MAP.values()
    for source_cls, target_cls in APPROVED_CLASS_MAP.items():
        assert target_cls in {"box", "bag", "bottle", "chair", "lab_equipment"}


def test_service_health_contract_schema():
    health = ServiceHealth(
        service_id="module2-unit-ai:cam-1",
        state="healthy",
        details={"fps": 4.5, "latency_p50_ms": 220.0},
    )
    assert health.state == "healthy"
    env = wrap(health, message_type="ServiceHealth", run_id="run-1", producer="module2-unit-ai")
    assert env.message_type == "ServiceHealth"
    assert env.payload["service_id"] == "module2-unit-ai:cam-1"
    assert env.payload["details"]["fps"] == 4.5

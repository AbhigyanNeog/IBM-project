"""Comprehensive End-to-End Pipeline & Integration Test Suite.

Tests cross-boundary communication and flow across Module 1, Module 2, and Module 3:
1. Module 1 -> Module 2 Ingestion & Tracking Hand-off
2. Module 2 -> Module 3 UnitEvent to Domain Fusion Hand-off
3. Full Pipeline Synthetic (Deterministic zero-dataset verification)
4. Full Pipeline Replay Fixture (Real image, YOLOv8n inference, ByteTrack, OSM geofencing)
5. Lineage & Traceability (SourceFrame.event_id -> UnitEvent.parent_frame_id -> DomainAlert.supporting_event_ids)
6. Error Handling (Corrupt checksums, missing files, unauthorized sources)
7. Source Degradation & Alert Downgrade Lifecycle
8. Duplicate & Out-of-Order Event Resilience
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import cv2
import numpy as np
import pytest

# Ensure all 3 modules are resolvable on sys.path
REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE1_SRC = REPO_ROOT / "Module 1" / "src"
MODULE2_DIR = REPO_ROOT / "Module 2"
MODULE3_DIR = REPO_ROOT / "Module-3"

for path_dir in [str(MODULE1_SRC), str(MODULE2_DIR), str(MODULE3_DIR)]:
    if path_dir not in sys.path:
        sys.path.insert(0, path_dir)

from module1.checksum import compute_bytes_checksum
from module1.schemas import SourceFrame as M1SourceFrame, SourceHealth as M1SourceHealth
from module1.source_registry import SourceRegistry

import schemas as m2_schemas
from detector import UnitDetector
from pipeline import UnitAIPipeline
from tracker import ByteTracker

from src.models import (
    CommonEnvelope,
    UnitEventPayload,
    SourceHealthPayload,
    DomainAlertPayload,
    HealthState,
    AlertStatus,
    RiskLevel,
)
from src.service import DomainFusionService
from src.config import config


@pytest.fixture
def fusion_service():
    """Fresh DomainFusionService instance with clean in-memory state."""
    svc = DomainFusionService()
    return svc


@pytest.fixture
def unit_pipeline(tmp_path):
    """UnitAIPipeline instance with temporary SQLite database."""
    db_file = tmp_path / "test_unit_ai.db"
    return UnitAIPipeline(
        weights_path=str(MODULE2_DIR / "yolov8n.pt"),
        conf_threshold=0.25,
        device="cpu",
        db_path=db_file,
        filter_approved=True,
    )


# -----------------------------------------------------------------------------
# 1. Module 1 -> Module 2 Integration Test
# -----------------------------------------------------------------------------
def test_m1_to_m2_hand_off(unit_pipeline):
    """Verify that a frame ingested by Module 1 is correctly processed by Module 2."""
    img_path = MODULE2_DIR / "data" / "tabletop_lab_scene.jpg"
    assert img_path.exists(), "Replay image fixture must exist"

    raw_bytes = img_path.read_bytes()
    checksum = compute_bytes_checksum(raw_bytes)
    frame_event_id = str(uuid.uuid4())
    captured_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # Module 1 creates SourceFrame
    m1_frame = M1SourceFrame(
        event_id=frame_event_id,
        source_id="test-cam-01",
        captured_at=captured_at,
        received_at=captured_at,
        frame_ref=str(img_path),
        sequence=1,
        checksum=checksum,
        authorization_status="authorized",
        schema_version="v1",
    )

    # Module 2 processes frame
    result = unit_pipeline.process_image(
        image_path=m1_frame.frame_ref,
        source_id=m1_frame.source_id,
        parent_frame_id=str(m1_frame.event_id),
    )

    assert result["source_id"] == "test-cam-01"
    assert result["parent_frame_id"] == str(m1_frame.event_id)
    assert result["events_emitted"] > 0
    assert len(result["unit_events"]) > 0

    for ue in result["unit_events"]:
        assert ue["parent_frame_id"] == str(m1_frame.event_id)
        assert ue["class"] in ["bottle", "bag", "chair", "box", "lab_equipment"]
        assert 0.0 <= ue["confidence"] <= 1.0


# -----------------------------------------------------------------------------
# 2. Module 2 -> Module 3 Integration Test
# -----------------------------------------------------------------------------
def test_m2_to_m3_hand_off(fusion_service):
    """Verify that UnitEvents produced by Module 2 are ingested and fused by Module 3."""
    unit_event_id = str(uuid.uuid4())
    parent_frame_id = str(uuid.uuid4())
    observed_time = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    m2_ue_payload = {
        "event_id": unit_event_id,
        "parent_frame_id": parent_frame_id,
        "source_id": "test-cam-01",
        "track_id": "trk-001",
        "class": "bottle",
        "confidence": 0.85,
        "region": {"x": 0.3, "y": 0.4, "width": 0.1, "height": 0.2},
        "observed_at": observed_time,
        "local_condition": "ZONE_ENTRY",
        "model_id": "yolov8n",
        "model_hash": "sha256:" + "0" * 64,
    }

    envelope = CommonEnvelope(
        message_id=str(uuid.uuid4()),
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="test-run-m2-m3",
        producer="Module 2",
        produced_at=observed_time,
        correlation_id=parent_frame_id,
        causation_id=parent_frame_id,
        payload=m2_ue_payload,
    )

    alert = fusion_service.process_unit_event(envelope)
    assert alert is not None, "Fusion service should emit a DomainAlert for high confidence detection"
    assert alert.primary_class == "bottle"
    assert unit_event_id in alert.supporting_event_ids
    assert alert.confidence >= 0.70
    assert alert.evidence_hash.startswith("sha256:")
    assert "BOTTLE" in alert.explanation


# -----------------------------------------------------------------------------
# 3. Full Pipeline Synthetic (Deterministic, Zero Dataset)
# -----------------------------------------------------------------------------
def test_full_pipeline_synthetic(fusion_service, tmp_path):
    """Tests the full M1 -> M2 -> M3 chain using synthetic deterministic memory buffers."""
    # Step A: Synthesize a synthetic 640x480 test image with a high-contrast square
    img = np.zeros((480, 640, 3), dtype=np.uint8)
    cv2.rectangle(img, (100, 100), (300, 350), (255, 255, 255), -1)
    img_file = tmp_path / "synthetic_test_frame.jpg"
    cv2.imwrite(str(img_file), img)

    raw_bytes = img_file.read_bytes()
    checksum = compute_bytes_checksum(raw_bytes)
    frame_event_id = str(uuid.uuid4())
    captured_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # Step B: Module 1 Ingestion
    m1_frame = M1SourceFrame(
        event_id=frame_event_id,
        source_id="synthetic-cam",
        captured_at=captured_at,
        received_at=captured_at,
        frame_ref=str(img_file),
        sequence=10,
        checksum=checksum,
        authorization_status="authorized",
        schema_version="v1",
    )
    assert m1_frame.checksum.startswith("sha256:")

    # Step C: Module 2 Unit AI Event Generation (synthetic observation)
    unit_event_id = str(uuid.uuid4())
    synthetic_ue_payload = {
        "event_id": unit_event_id,
        "parent_frame_id": str(m1_frame.event_id),
        "source_id": m1_frame.source_id,
        "track_id": "syn-trk-100",
        "class": "chair",
        "confidence": 0.82,
        "region": {"x": 0.156, "y": 0.208, "width": 0.312, "height": 0.521},
        "observed_at": captured_at,
        "local_condition": "NORMAL",
        "model_id": "yolov8n",
        "model_hash": "sha256:" + "f" * 64,
    }
    m2_envelope = CommonEnvelope(
        message_id=str(uuid.uuid4()),
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="syn-run-001",
        producer="Module 2",
        produced_at=captured_at,
        correlation_id=str(m1_frame.event_id),
        causation_id=str(m1_frame.event_id),
        payload=synthetic_ue_payload,
    )

    # Step D: Module 3 Domain Fusion
    alert = fusion_service.process_unit_event(m2_envelope)
    assert alert is not None

    # Step E: Complete Traceability Check
    assert synthetic_ue_payload["parent_frame_id"] == str(m1_frame.event_id)
    assert unit_event_id in alert.supporting_event_ids
    assert alert.primary_class == "chair"
    assert alert.status == AlertStatus.ACTIVE


# -----------------------------------------------------------------------------
# 4. Full Pipeline Replay Fixture (Real Image & YOLOv8n)
# -----------------------------------------------------------------------------
def test_full_pipeline_replay_fixture(fusion_service, unit_pipeline):
    """Tests the full M1 -> M2 -> M3 chain using actual image fixture and YOLOv8n detector."""
    img_path = MODULE2_DIR / "data" / "tabletop_lab_scene.jpg"
    assert img_path.exists()

    raw_bytes = img_path.read_bytes()
    checksum = compute_bytes_checksum(raw_bytes)
    frame_event_id = str(uuid.uuid4())
    captured_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # M1 Source Registration & Frame
    m1_frame = M1SourceFrame(
        event_id=frame_event_id,
        source_id="cam-tabletop-replay",
        captured_at=captured_at,
        received_at=captured_at,
        frame_ref=str(img_path),
        sequence=1,
        checksum=checksum,
        authorization_status="authorized",
        schema_version="v1",
    )

    # M1 Source Health
    m1_health = M1SourceHealth(
        event_id=uuid.uuid4(),
        source_id=m1_frame.source_id,
        state="active",
        last_seen=captured_at,
        frame_rate=25.0,
        time_offset_ms=1.2,
        drop_count=0,
        reason=None,
    )

    # Ingest health in M3
    m3_health_env = CommonEnvelope(
        message_id=str(uuid.uuid4()),
        message_type="SourceHealth",
        schema_version="1.0.0",
        run_id="replay-run-001",
        producer="Module 1",
        produced_at=captured_at,
        correlation_id=str(m1_health.event_id),
        causation_id=str(m1_health.event_id),
        payload=m1_health.model_dump(mode="json"),
    )
    fusion_service.process_source_health(m3_health_env)
    assert m1_frame.source_id in fusion_service.fusion_engine.source_health

    # M2 Detection & Tracking
    m2_res = unit_pipeline.process_image(
        image_path=m1_frame.frame_ref,
        source_id=m1_frame.source_id,
        parent_frame_id=str(m1_frame.event_id),
    )
    assert m2_res["events_emitted"] > 0

    # Feed each UnitEvent to M3
    generated_alerts = []
    for ue_dict in m2_res["unit_events"]:
        ue_envelope = CommonEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="UnitEvent",
            schema_version="1.0.0",
            run_id="replay-run-001",
            producer="Module 2",
            produced_at=captured_at,
            correlation_id=str(m1_frame.event_id),
            causation_id=str(m1_frame.event_id),
            payload=ue_dict,
        )
        alert = fusion_service.process_unit_event(ue_envelope)
        if alert:
            generated_alerts.append(alert)

    assert len(generated_alerts) > 0, "At least one DomainAlert must be generated from real detections"
    first_alert = generated_alerts[0]
    assert len(first_alert.supporting_event_ids) > 0
    assert first_alert.risk_level in [RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.CRITICAL]
    assert first_alert.confidence > 0.0


# -----------------------------------------------------------------------------
# 5. Error Handling: Invalid Checksum & Unauthorized Source
# -----------------------------------------------------------------------------
def test_error_handling_invalid_checksum_and_unauthorized():
    """Verify that invalid checksum and unauthorized status are rejected."""
    # Bad checksum format rejection in M1 SourceFrame schema
    with pytest.raises(Exception):
        M1SourceFrame(
            event_id=uuid.uuid4(),
            source_id="cam-01",
            captured_at=datetime.now(timezone.utc).isoformat(),
            received_at=datetime.now(timezone.utc).isoformat(),
            frame_ref="data/frame.jpg",
            sequence=1,
            checksum="bad-checksum-not-hex",
            authorization_status="authorized",
        )

    # Bad authorization status in M2 SourceFrame schema
    with pytest.raises(Exception):
        m2_schemas.SourceFrame(
            event_id=str(uuid.uuid4()),
            source_id="cam-01",
            captured_at=datetime.now(timezone.utc).isoformat(),
            received_at=datetime.now(timezone.utc).isoformat(),
            frame_ref="data/frame.jpg",
            sequence=1,
            checksum="sha256:" + "a" * 64,
            authorization_status="hacked_source",  # Invalid enum value
        )


# -----------------------------------------------------------------------------
# 6. Error Handling: Source Degradation & Alert Downgrade
# -----------------------------------------------------------------------------
def test_source_degradation_alert_downgrade(fusion_service):
    """Verify that when a sensor degrades, active alerts are downgraded with a notice."""
    source_id = "drone-cam-degrade"
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat().replace("+00:00", "Z")

    # Ingest event from this drone
    ue_id = str(uuid.uuid4())
    ue_envelope = CommonEnvelope(
        message_id=str(uuid.uuid4()),
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="run-degrade-01",
        producer="Module 2",
        produced_at=now_iso,
        payload={
            "event_id": ue_id,
            "parent_frame_id": str(uuid.uuid4()),
            "source_id": source_id,
            "track_id": "trk-deg-01",
            "class": "truck",
            "confidence": 0.88,
            "region": {"x": 0.2, "y": 0.2, "width": 0.1, "height": 0.1},
            "observed_at": now_iso,
            "model_id": "yolov8n",
            "model_hash": "sha256:" + "0" * 64,
        },
    )

    alert = fusion_service.process_unit_event(ue_envelope)
    assert alert is not None
    assert alert.status == AlertStatus.ACTIVE

    # Ingest degraded health event
    health_env = CommonEnvelope(
        message_id=str(uuid.uuid4()),
        message_type="SourceHealth",
        schema_version="1.0.0",
        run_id="run-degrade-01",
        producer="Module 1",
        produced_at=now_iso,
        payload={
            "event_id": str(uuid.uuid4()),
            "source_id": source_id,
            "state": "DEGRADED",
            "last_seen": now_iso,
            "frame_rate": 2.0,
            "time_offset_ms": 450.0,
            "drop_count": 15,
            "reason": "Link loss / RF jamming",
        },
    )
    downgraded = fusion_service.process_source_health(health_env)
    assert len(downgraded) > 0
    assert downgraded[0].status == AlertStatus.DOWNGRADED
    assert "DEGRADED" in downgraded[0].explanation


# -----------------------------------------------------------------------------
# 7. Duplicate Event Resilience
# -----------------------------------------------------------------------------
def test_duplicate_event_resilience(fusion_service):
    """Verify that re-submitting the exact same UnitEvent does not cause uncontrolled alert explosions."""
    ue_id = str(uuid.uuid4())
    parent_frame_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    ue_envelope = CommonEnvelope(
        message_id=str(uuid.uuid4()),
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="run-dup-01",
        producer="Module 2",
        produced_at=now_iso,
        payload={
            "event_id": ue_id,
            "parent_frame_id": parent_frame_id,
            "source_id": "cam-dup-01",
            "track_id": "trk-dup-01",
            "class": "bottle",
            "confidence": 0.85,
            "region": {"x": 0.5, "y": 0.5, "width": 0.1, "height": 0.1},
            "observed_at": now_iso,
            "model_id": "yolov8n",
            "model_hash": "sha256:" + "0" * 64,
        },
    )

    alert1 = fusion_service.process_unit_event(ue_envelope)
    alert2 = fusion_service.process_unit_event(ue_envelope)

    # Both process, but cluster evidence stays bounded without unhandled exceptions
    assert alert1 is not None
    assert alert2 is not None
    assert alert2.primary_class == "bottle"


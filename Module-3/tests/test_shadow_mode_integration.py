"""
Tests for Module 3 Stage 1: Kinematic Shadow-Mode Integration.

Verifies:
  1. Shadow mode produces structured anomaly evidence.
  2. Baseline risk score is identical with/without shadow mode.
  3. Baseline risk level is identical with/without shadow mode.
  4. No extra NATS messages are published (exact single publish callback).
  5. Module 4 interface compatibility and zero side-effects.
  6. Missing kinematics features fail safely without crashing.
  7. Invalid model outputs or runtime exceptions fail safely.
  8. Uninitialized or failed model loading does not block baseline.
  9. Stale events are gated correctly (> 5.0s drift).
  10. Model provenance (version, SHA-256, timestamps, IDs) is preserved.
  11. Dynamic shadow mode toggle (enable/disable/rollback).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
import pytest

from src.config import config
from src.models import CommonEnvelope, DomainAlertPayload, RiskLevel
from src.service import DomainFusionService
from src.anomaly_fusion import (
    KINEMATIC_MODEL_NAME,
    KINEMATIC_MODEL_VERSION,
    DEFAULT_KINEMATIC_ONNX_HASH,
    OUTPUT_LABEL,
)


@pytest.fixture
def service() -> DomainFusionService:
    s = DomainFusionService()
    s.enable_shadow_mode = True
    s.clear_shadow_evidence()
    s.reset_shadow_metrics()
    return s


def make_unit_envelope(
    event_id: str = "evt-shadow-01",
    source_id: str = "cam-stage1-01",
    track_id: str = "track-88",
    observed_at: str | None = None,
    speed: float = 1.45,
    accel: float = 2.10,
    dwell_time: float = 4.5,
    include_kinematics: bool = True,
    local_condition: str | None = None,
) -> CommonEnvelope:
    """Helper to construct a valid UnitEvent envelope with kinematic telemetry."""
    if observed_at is None:
        observed_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    attrs = {}
    if include_kinematics:
        attrs["kinematics"] = {
            "track_id": track_id,
            "source_id": source_id,
            "timestamp": observed_at,
            "center": {"x": 0.50, "y": 0.50},
            "bbox": {"x": 0.45, "y": 0.40, "width": 0.10, "height": 0.20},
            "velocity": {"x": speed * 0.7, "y": speed * 0.7, "magnitude": speed},
            "acceleration": {"x": accel * 0.7, "y": accel * 0.7, "magnitude": accel},
            "direction": {"degrees": 45.0},
            "dwell_seconds": dwell_time,
            "is_stationary": False,
            "trajectory": [
                {"center_x": 0.40, "center_y": 0.40, "vx": 0.5, "vy": 0.5, "speed": 0.7},
                {"center_x": 0.45, "center_y": 0.45, "vx": 0.8, "vy": 0.8, "speed": 1.1},
                {"center_x": 0.50, "center_y": 0.50, "vx": 1.0, "vy": 1.0, "speed": speed},
            ],
        }

    payload = {
        "event_id": event_id,
        "parent_frame_id": "frame-001",
        "model_id": "yolov8-edge",
        "model_hash": "sha256:" + "a" * 64,
        "class": "person",
        "track_id": track_id,
        "source_id": source_id,
        "confidence": 0.89,
        "region": {"x": 0.45, "y": 0.40, "width": 0.10, "height": 0.20},
        "observed_at": observed_at,
        "local_condition": local_condition,
        "attributes": attrs,
    }

    return CommonEnvelope(
        message_id="msg-" + event_id,
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="run-stage1-verify",
        producer="Module 2",
        produced_at=observed_at,
        correlation_id="corr-" + event_id,
        causation_id="cause-" + event_id,
        payload=payload,
    )


# ---------------------------------------------------------------------------
# Test 1: Shadow mode produces structured anomaly evidence
# ---------------------------------------------------------------------------

def test_shadow_mode_produces_anomaly_evidence(service):
    env = make_unit_envelope(event_id="evt-01", track_id="track-01")
    alert = service.process_unit_event(env)

    assert alert is not None
    assert alert.shadow_evidence is not None
    sh = alert.shadow_evidence

    assert sh["event_id"] == "evt-01"
    assert sh["track_id"] == "track-01"
    assert sh["source_id"] == "cam-stage1-01"
    assert sh["output_label"] == OUTPUT_LABEL
    assert sh["is_available"] is True
    assert sh["is_stale"] is False
    assert sh["model_version"] == KINEMATIC_MODEL_VERSION
    assert sh["evidence_id"].startswith("EV-FUSED-")

    # Retrieved also from service repository
    repo_sh = service.get_latest_shadow_evidence(track_id="track-01")
    assert repo_sh is not None
    assert repo_sh["event_id"] == "evt-01"


# ---------------------------------------------------------------------------
# Test 2: Baseline risk score and level remain strictly identical
# ---------------------------------------------------------------------------

def test_baseline_risk_score_and_level_unchanged():
    env1 = make_unit_envelope(event_id="evt-comp-01", track_id="track-comp")
    env2 = make_unit_envelope(event_id="evt-comp-02", track_id="track-comp")

    # Run 1: with shadow mode ENABLED
    s1 = DomainFusionService()
    s1.enable_shadow_mode = True
    alert_shadow = s1.process_unit_event(env1)

    # Run 2: with shadow mode DISABLED (pure baseline)
    s2 = DomainFusionService()
    s2.enable_shadow_mode = False
    alert_baseline = s2.process_unit_event(env2)

    assert alert_shadow is not None
    assert alert_baseline is not None

    # Baseline scores MUST be identical
    assert alert_shadow.risk_score == alert_baseline.risk_score
    assert alert_shadow.risk_level == alert_baseline.risk_level
    assert alert_shadow.confidence == alert_baseline.confidence
    assert alert_shadow.primary_class == alert_baseline.primary_class
    assert alert_shadow.zone == alert_baseline.zone

    # Shadow evidence exists in s1, but is None in s2
    assert alert_shadow.shadow_evidence is not None
    assert alert_baseline.shadow_evidence is None


# ---------------------------------------------------------------------------
# Test 3: No additional NATS messages are published
# ---------------------------------------------------------------------------

def test_no_extra_nats_messages_published(service):
    published = []

    def mock_publish(subject: str, data: dict):
        published.append({"subject": subject, "data": data})

    service.set_publisher(mock_publish)

    env = make_unit_envelope(event_id="evt-pub-01", track_id="track-pub")
    service.process_unit_event(env)

    # Must be published exactly once on domain_alert_subject
    assert len(published) == 1
    assert published[0]["subject"] == config.domain_alert_subject
    payload = published[0]["data"]["payload"]

    # Verify shadow_evidence was excluded from network JSON payload
    assert "shadow_evidence" not in payload
    # Verify standard contract fields are intact
    assert "alert_id" in payload
    assert "risk_score" in payload
    assert "risk_level" in payload


# ---------------------------------------------------------------------------
# Test 4: Module 4 compatibility (zero side-effects on recommendations)
# ---------------------------------------------------------------------------

def test_module4_compatibility(service):
    env = make_unit_envelope(event_id="evt-m4-01", track_id="track-m4")
    alert = service.process_unit_event(env)

    # Dump alert as it would be serialized for Module 4
    serialized = alert.model_dump(mode="json")
    assert "shadow_evidence" not in serialized

    # Check Module 4 required fields
    required = ["alert_id", "supporting_event_ids", "risk_level", "confidence", "explanation", "missing_evidence", "valid_until"]
    for r in required:
        assert r in serialized


# ---------------------------------------------------------------------------
# Test 5: Missing kinematics fail safely without crashing
# ---------------------------------------------------------------------------

def test_missing_kinematics_fails_safely(service):
    # Event with no kinematics
    env = make_unit_envelope(
        event_id="evt-no-kin-01",
        track_id="track-no-kin",
        include_kinematics=False,
    )
    alert = service.process_unit_event(env)

    assert alert is not None
    assert alert.shadow_evidence is not None
    sh = alert.shadow_evidence

    # Must not crash, but correctly flag unavailable
    assert sh["is_available"] is False
    assert sh["failure_reason"] is not None
    assert "Missing kinematics" in sh["failure_reason"]
    # Score must be None (zero-substitution prevented)
    assert sh["kinematic_anomaly_score"] is None


# ---------------------------------------------------------------------------
# Test 6: Invalid model output or runtime exception fails safely
# ---------------------------------------------------------------------------

def test_runtime_exception_fails_safely(service):
    # Mock detector that raises an unexpected runtime exception
    class ExplodingDetector:
        def score_kinematic_trajectory(self, *args, **kwargs):
            raise RuntimeError("Simulated inference out-of-memory error")

    service.anomaly_detector = ExplodingDetector()

    env = make_unit_envelope(event_id="evt-err-01", track_id="track-err")
    alert = service.process_unit_event(env)

    # Baseline processing MUST succeed despite shadow explosion
    assert alert is not None
    assert alert.risk_score > 0.0

    sh = alert.shadow_evidence
    assert sh is not None
    assert sh["is_available"] is False
    assert "Simulated inference out-of-memory" in str(sh.get("failure_reason"))


# ---------------------------------------------------------------------------
# Test 7: Uninitialized / missing detector does not block baseline
# ---------------------------------------------------------------------------

def test_uninitialized_detector_does_not_block(service):
    service.anomaly_detector = None

    env = make_unit_envelope(event_id="evt-no-det-01", track_id="track-no-det")
    alert = service.process_unit_event(env)

    assert alert is not None
    sh = alert.shadow_evidence
    assert sh is not None
    assert sh["is_available"] is False
    assert "Anomaly detector not initialized" in str(sh["failure_reason"])


# ---------------------------------------------------------------------------
# Test 8: Stale events are gated correctly (> 5.0s drift)
# ---------------------------------------------------------------------------

def test_stale_event_gating(service):
    # Timestamp set to 30 seconds in the past
    stale_epoch = time.time() - 30.0
    stale_iso = datetime.fromtimestamp(stale_epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")

    env = make_unit_envelope(
        event_id="evt-stale-01",
        track_id="track-stale",
        observed_at=stale_iso,
    )
    alert = service.process_unit_event(env)

    assert alert is not None
    sh = alert.shadow_evidence
    assert sh is not None

    # Must be gated as stale
    assert sh["is_stale"] is True
    assert sh["gating_status"] == "STALE_GATED"
    assert "Temporal drift" in sh["staleness_reason"]


# ---------------------------------------------------------------------------
# Test 9: Model provenance preservation
# ---------------------------------------------------------------------------

def test_model_provenance_preservation(service):
    env = make_unit_envelope(event_id="evt-prov-01", track_id="track-prov")
    alert = service.process_unit_event(env)

    sh = alert.shadow_evidence
    assert sh["model_version"] == KINEMATIC_MODEL_VERSION
    assert sh["model_hash_sha256"] == DEFAULT_KINEMATIC_ONNX_HASH
    assert sh["source_id"] == "cam-stage1-01"
    assert sh["track_id"] == "track-prov"
    assert sh["event_id"] == "evt-prov-01"
    assert isinstance(sh["total_shadow_latency_ms"], float)


# ---------------------------------------------------------------------------
# Test 10: Dynamic shadow mode toggle
# ---------------------------------------------------------------------------

def test_shadow_mode_toggle(service):
    env = make_unit_envelope(event_id="evt-toggle-01", track_id="track-toggle")

    # 1. Disabled
    service.enable_shadow_mode = False
    a1 = service.process_unit_event(env)
    assert a1.shadow_evidence is None
    assert service.get_latest_shadow_evidence("track-toggle") is None

    # 2. Enabled
    service.enable_shadow_mode = True
    a2 = service.process_unit_event(env)
    assert a2.shadow_evidence is not None
    assert service.get_latest_shadow_evidence("track-toggle") is not None

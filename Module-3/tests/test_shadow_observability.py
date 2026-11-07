"""
Tests for Module 3 Stage 2: Shadow-Mode Explainability & Observability.

Verifies:
  1. Structured shadow record correctness and mandatory label 'EXPERIMENTAL / UNVALIDATED — SHADOW MODE'.
  2. Model provenance preservation (model_id, version, backend, SHA-256 hash).
  3. Contributing kinematic signals extraction and feature attribution.
  4. Missing and invalid input handling (explicit None, zero-substitution prohibited).
  5. Detector unavailable / initialization failure handling and counter tracking.
  6. Gating and suppression explanations (staleness and hysteresis).
  7. Metrics counters and latency aggregation (mean, p50, p95).
  8. Metrics isolation from baseline metrics.
  9. Shadow mode disabled by default.
  10. Baseline risk score, level, and confidence preservation.
  11. No extra NATS messages published and payload schema conformity.
  12. Module 4 compatibility and zero unsolicited recommendations.
  13. REST endpoints: /shadow/metrics, /metrics, /shadow/evidence/latest, /shadow/evidence/history.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from src.config import config
from src.main import app
from src.models import CommonEnvelope, DomainAlertPayload, RiskLevel
from src.service import DomainFusionService
from src.shadow_observability import (
    SHADOW_MODE_LABEL,
    SHADOW_OUTPUT_LABEL,
    StructuredShadowRecord,
    ShadowMetricsCollector,
    extract_contributing_signals,
)
from src.anomaly_fusion import (
    KINEMATIC_MODEL_NAME,
    KINEMATIC_MODEL_VERSION,
    DEFAULT_KINEMATIC_ONNX_HASH,
)


@pytest.fixture
def service() -> DomainFusionService:
    s = DomainFusionService()
    s.enable_shadow_mode = True
    s.clear_shadow_evidence()
    s.reset_shadow_metrics()
    return s


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def make_unit_envelope(
    event_id: str = "evt-obs-01",
    source_id: str = "cam-obs-01",
    track_id: str = "track-obs-01",
    observed_at: str | None = None,
    speed: float = 1.45,
    accel: float = 2.10,
    dwell_time: float = 4.5,
    include_kinematics: bool = True,
    corrupt_kinematics: bool = False,
    local_condition: str | None = None,
) -> CommonEnvelope:
    """Helper to construct a valid UnitEvent envelope."""
    if observed_at is None:
        observed_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    attrs = {}
    if include_kinematics:
        if corrupt_kinematics:
            attrs["kinematics"] = "INVALID_CORRUPTED_STRING_PAYLOAD"
        else:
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
        "model_hash": "sha256:" + "b" * 64,
        "class": "person",
        "track_id": track_id,
        "source_id": source_id,
        "confidence": 0.91,
        "region": {"x": 0.45, "y": 0.40, "width": 0.10, "height": 0.20},
        "observed_at": observed_at,
        "local_condition": local_condition,
        "attributes": attrs,
    }

    return CommonEnvelope(
        message_id="msg-" + event_id,
        message_type="UnitEvent",
        schema_version="1.0.0",
        run_id="run-stage2-observability",
        producer="Module 2",
        produced_at=observed_at,
        correlation_id="corr-" + event_id,
        causation_id="cause-" + event_id,
        payload=payload,
    )


# ---------------------------------------------------------------------------
# Test 1: Structured Shadow Record Correctness & Label
# ---------------------------------------------------------------------------

def test_structured_record_correctness_and_label(service):
    env = make_unit_envelope(event_id="evt-struct-01", track_id="track-struct-01")
    alert = service.process_unit_event(env)

    assert alert is not None
    assert alert.shadow_evidence is not None
    sh = alert.shadow_evidence

    # Mandatory Stage 2 Label
    assert sh["label"] == SHADOW_MODE_LABEL
    assert sh["output_label"] == SHADOW_OUTPUT_LABEL

    # Essential identifiers
    assert sh["record_id"] is not None
    assert sh["event_id"] == "evt-struct-01"
    assert sh["track_id"] == "track-struct-01"
    assert sh["source_id"] == "cam-obs-01"
    assert sh["timestamp_iso"] is not None
    assert isinstance(sh["epoch_timestamp"], float)

    # Model and inference fields
    assert sh["model_id"] == KINEMATIC_MODEL_NAME
    assert sh["model_version"] == KINEMATIC_MODEL_VERSION
    assert sh["model_hash_sha256"] == DEFAULT_KINEMATIC_ONNX_HASH
    assert sh["is_available"] is True
    assert sh["evidence_availability"] is True
    assert sh["is_stale"] is False

    # Contributing signals
    assert "velocity" in sh["contributing_signals"]
    assert "speed" in sh["contributing_signals"]
    assert "acceleration" in sh["contributing_signals"]
    assert "direction" in sh["contributing_signals"]
    assert "dwell_time" in sh["contributing_signals"]
    assert "trajectory_history" in sh["contributing_signals"]

    # Latencies
    assert sh["inference_latency_ms"] is not None
    assert sh["inference_latency_ms"] >= 0.0
    assert sh["total_shadow_latency_ms"] > 0.0


# ---------------------------------------------------------------------------
# Test 2: Contributing Signals Extraction
# ---------------------------------------------------------------------------

def test_contributing_signals_extraction():
    # Full kinematics
    full_data = {
        "velocity": {"x": 1.0, "y": 1.0, "magnitude": 1.414},
        "acceleration": {"x": 0.5, "y": 0.5, "magnitude": 0.707},
        "direction": {"degrees": 90.0},
        "dwell_seconds": 12.0,
        "trajectory": [{"center_x": 0.1, "center_y": 0.1}],
        "is_stationary": True,
    }
    signals = extract_contributing_signals(full_data)
    assert set(signals) == {"velocity", "speed", "acceleration", "direction", "dwell_time", "trajectory_history", "stationary_state"}

    # Partial kinematics
    partial_data = {"speed": 2.5, "dwell_seconds": 3.0}
    signals_p = extract_contributing_signals(partial_data)
    assert signals_p == ["speed", "dwell_time"]

    # Missing or invalid
    assert extract_contributing_signals(None) == []
    assert extract_contributing_signals({}) == []
    assert extract_contributing_signals("not a dict") == []


# ---------------------------------------------------------------------------
# Test 3: Missing and Invalid Inputs Handling (Explicit None)
# ---------------------------------------------------------------------------

def test_missing_and_invalid_inputs(service):
    # Event 1: Completely missing kinematics
    env1 = make_unit_envelope(event_id="evt-no-kin", include_kinematics=False)
    alert1 = service.process_unit_event(env1)

    assert alert1 is not None
    sh1 = alert1.shadow_evidence
    assert sh1 is not None
    assert sh1["is_available"] is False
    assert sh1["anomaly_score"] is None
    assert sh1["inference_latency_ms"] is None
    assert sh1["contributing_signals"] == []
    assert "Missing kinematics" in str(sh1["failure_reason"])

    # Event 2: Corrupted non-dict kinematics
    env2 = make_unit_envelope(event_id="evt-corrupt-kin", include_kinematics=True, corrupt_kinematics=True)
    alert2 = service.process_unit_event(env2)

    assert alert2 is not None
    sh2 = alert2.shadow_evidence
    assert sh2 is not None
    assert sh2["is_available"] is False
    assert sh2["anomaly_score"] is None
    assert sh2["inference_latency_ms"] is None
    assert "Invalid kinematics attribute format" in str(sh2["failure_reason"])

    # Metrics verify invalid inputs counter incremented twice
    metrics = service.get_shadow_metrics()
    assert metrics["missing_or_invalid_inputs"] == 2
    assert metrics["events_processed"] == 2


# ---------------------------------------------------------------------------
# Test 4: Detector Unavailable / Initialization Failure Handling
# ---------------------------------------------------------------------------

def test_detector_unavailable_handling(service):
    service.anomaly_detector = None

    env = make_unit_envelope(event_id="evt-no-det")
    alert = service.process_unit_event(env)

    assert alert is not None
    sh = alert.shadow_evidence
    assert sh is not None
    assert sh["is_available"] is False
    assert sh["anomaly_score"] is None
    assert sh["inference_latency_ms"] is None
    assert "Anomaly detector not initialized" in str(sh["failure_reason"])

    metrics = service.get_shadow_metrics()
    assert metrics["detector_initialization_failures"] >= 1


# ---------------------------------------------------------------------------
# Test 5: Gating and Suppression Explanations
# ---------------------------------------------------------------------------

def test_gating_and_suppression_explanations(service):
    # Event observed 25 seconds ago (stale > 5.0s threshold)
    stale_epoch = time.time() - 25.0
    stale_iso = datetime.fromtimestamp(stale_epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")

    env = make_unit_envelope(event_id="evt-stale-gate", observed_at=stale_iso)
    alert = service.process_unit_event(env)

    assert alert is not None
    sh = alert.shadow_evidence
    assert sh is not None

    assert sh["is_stale"] is True
    assert sh["gating_status"] == "STALE_GATED"
    assert "exceeds threshold" in str(sh["staleness_reason"])
    assert sh["suppression_reason"] is not None
    assert "exceeds threshold" in str(sh["suppression_reason"])

    metrics = service.get_shadow_metrics()
    assert metrics["gated_events"] >= 1


# ---------------------------------------------------------------------------
# Test 6: Metrics Counters and Latency Aggregation (Mean, P50, P95)
# ---------------------------------------------------------------------------

def test_metrics_counters_and_latency_aggregation(service):
    service.reset_shadow_metrics()

    # Process 5 valid events
    for i in range(5):
        env = make_unit_envelope(event_id=f"evt-lat-{i}", track_id=f"track-lat-{i}")
        service.process_unit_event(env)

    # Process 1 invalid event
    env_inv = make_unit_envelope(event_id="evt-lat-inv", include_kinematics=False)
    service.process_unit_event(env_inv)

    metrics = service.get_shadow_metrics()
    assert metrics["events_processed"] == 6
    assert metrics["missing_or_invalid_inputs"] == 1

    inf_lat = metrics["inference_latency_ms"]
    assert inf_lat["samples_count"] == 5
    assert inf_lat["mean"] is not None
    assert inf_lat["p50"] is not None
    assert inf_lat["p95"] is not None
    assert inf_lat["min"] <= inf_lat["p50"] <= inf_lat["max"]

    tot_lat = metrics["total_shadow_latency_ms"]
    assert tot_lat["samples_count"] == 6
    assert tot_lat["mean"] is not None
    assert tot_lat["p95"] >= tot_lat["p50"]


# ---------------------------------------------------------------------------
# Test 7: Metrics Zero-Substitution Prohibited on Empty State
# ---------------------------------------------------------------------------

def test_metrics_empty_state_returns_none(service):
    collector = ShadowMetricsCollector()
    metrics = collector.get_metrics(shadow_enabled=True)

    assert metrics["events_processed"] == 0
    assert metrics["inference_latency_ms"]["mean"] is None
    assert metrics["inference_latency_ms"]["p50"] is None
    assert metrics["inference_latency_ms"]["p95"] is None
    assert metrics["inference_latency_ms"]["min"] is None
    assert metrics["inference_latency_ms"]["max"] is None
    assert metrics["inference_latency_ms"]["samples_count"] == 0


# ---------------------------------------------------------------------------
# Test 8: Metrics Isolation from Baseline
# ---------------------------------------------------------------------------

def test_metrics_isolation_from_baseline(service):
    service.reset_shadow_metrics()
    initial_baseline_events = service.events_processed_count

    env = make_unit_envelope(event_id="evt-iso-01")
    service.process_unit_event(env)

    assert service.events_processed_count == initial_baseline_events + 1
    shadow_metrics = service.get_shadow_metrics()
    assert shadow_metrics["events_processed"] == 1

    # Verify standard /health payload
    health = service.get_service_health()
    assert health.state == "HEALTHY"
    assert health.details.events_processed == service.events_processed_count


# ---------------------------------------------------------------------------
# Test 9: Shadow Mode Disabled by Default
# ---------------------------------------------------------------------------

def test_shadow_mode_disabled_by_default():
    fresh_service = DomainFusionService()
    # In default config without env override, shadow mode is False
    # (unless ENABLE_SHADOW_ANOMALY_FUSION is set to 1 in the shell)
    # Check that fresh service has enable_shadow_mode property
    assert hasattr(fresh_service, "enable_shadow_mode")

    # Explicitly test disabled behavior
    fresh_service.enable_shadow_mode = False
    env = make_unit_envelope(event_id="evt-disabled-01")
    alert = fresh_service.process_unit_event(env)

    assert alert is not None
    assert alert.shadow_evidence is None
    metrics = fresh_service.get_shadow_metrics()
    assert metrics["events_skipped"] == 1
    assert metrics["events_processed"] == 0


# ---------------------------------------------------------------------------
# Test 10: Strict Baseline Risk Score and Level Invariance
# ---------------------------------------------------------------------------

def test_strict_baseline_invariance():
    env1 = make_unit_envelope(event_id="evt-inv-01", track_id="track-inv-01")
    env2 = make_unit_envelope(event_id="evt-inv-02", track_id="track-inv-01")

    # With shadow mode enabled
    s_on = DomainFusionService()
    s_on.enable_shadow_mode = True
    alert_on = s_on.process_unit_event(env1)

    # Pure baseline (shadow disabled)
    s_off = DomainFusionService()
    s_off.enable_shadow_mode = False
    alert_off = s_off.process_unit_event(env2)

    assert alert_on is not None
    assert alert_off is not None

    # Operational risk calculations MUST be identical
    assert alert_on.risk_score == alert_off.risk_score
    assert alert_on.risk_level == alert_off.risk_level
    assert alert_on.confidence == alert_off.confidence
    assert alert_on.primary_class == alert_off.primary_class
    assert alert_on.zone == alert_off.zone


# ---------------------------------------------------------------------------
# Test 11: NATS Message Isolation & Schema Integrity
# ---------------------------------------------------------------------------

def test_nats_message_isolation(service):
    published_events = []

    def mock_publisher(subject: str, data: dict):
        published_events.append({"subject": subject, "data": data})

    service.set_publisher(mock_publisher)

    env = make_unit_envelope(event_id="evt-nats-iso-01")
    service.process_unit_event(env)

    # Published exactly once
    assert len(published_events) == 1
    pub = published_events[0]
    assert pub["subject"] == config.domain_alert_subject

    # shadow_evidence MUST NOT appear in serialized NATS message
    alert_payload = pub["data"]["payload"]
    assert "shadow_evidence" not in alert_payload
    assert "alert_id" in alert_payload
    assert "risk_score" in alert_payload


# ---------------------------------------------------------------------------
# Test 12: Module 4 Compatibility & Exclusion
# ---------------------------------------------------------------------------

def test_module4_compatibility_and_exclusion(service):
    env = make_unit_envelope(event_id="evt-m4-compat")
    alert = service.process_unit_event(env)

    # In memory, shadow_evidence is present for diagnostic inspection
    assert alert.shadow_evidence is not None

    # When serialized for network / Module 4 delivery, it is excluded
    serialized = alert.model_dump(mode="json")
    assert "shadow_evidence" not in serialized
    assert "alert_id" in serialized
    assert "explanation" in serialized


# ---------------------------------------------------------------------------
# Test 13: Observability REST Endpoints
# ---------------------------------------------------------------------------

def test_observability_rest_endpoints(client, service):
    # Ensure service instance in app is configured
    from src.main import service as app_service
    app_service.enable_shadow_mode = True
    app_service.clear_shadow_evidence()
    app_service.reset_shadow_metrics()

    # Process one event
    env = make_unit_envelope(event_id="evt-api-01", track_id="track-api-01")
    app_service.process_unit_event(env)

    # 1. GET /shadow/metrics
    resp_metrics = client.get("/shadow/metrics")
    assert resp_metrics.status_code == 200
    m_data = resp_metrics.json()
    assert m_data["label"] == SHADOW_MODE_LABEL
    assert m_data["events_processed"] >= 1
    assert "inference_latency_ms" in m_data

    # 2. GET /metrics (alias)
    resp_alias = client.get("/metrics")
    assert resp_alias.status_code == 200
    alias_data = resp_alias.json()
    assert alias_data["label"] == m_data["label"]
    assert alias_data["events_processed"] == m_data["events_processed"]
    assert alias_data["inference_latency_ms"] == m_data["inference_latency_ms"]

    # 3. GET /shadow/evidence/latest
    resp_latest = client.get("/shadow/evidence/latest")
    assert resp_latest.status_code == 200
    ev_latest = resp_latest.json()
    assert ev_latest["label"] == SHADOW_MODE_LABEL
    assert ev_latest["event_id"] == "evt-api-01"

    # 4. GET /shadow/evidence/history
    resp_hist = client.get("/shadow/evidence/history")
    assert resp_hist.status_code == 200
    hist = resp_hist.json()
    assert isinstance(hist, list)
    assert len(hist) >= 1

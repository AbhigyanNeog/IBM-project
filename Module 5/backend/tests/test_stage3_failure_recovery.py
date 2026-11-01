"""Dedicated Stage 3 Failure and Recovery Test Suite.

Verifies system resilience against non-ideal operational conditions:
1. Upstream service unavailable & graceful offline fallback.
2. Upstream API timeout handling.
3. Invalid payloads & malformed JSON rejection.
4. Missing fields & safe schema defaults.
5. Duplicate event deduplication & version monotonicity.
6. Out-of-order events handling.
7. WebSocket client disconnection & reconnection cleanup.
8. Stream version mismatch & server-detected gap resynchronization.
9. Missing evidence references handling.
10. Stale timestamps & freshness lifecycle transitions.
"""

import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest
import httpx

from app.config import Settings
from app.freshness.tracker import FreshnessLevel, FreshnessTracker
from app.integrations.upstream_collector import UpstreamCollector
from app.adapters.upstream_adapters import (
    normalize_module1_source,
    normalize_module1_event,
    normalize_module2_event,
    normalize_module3_alert,
    normalize_module4_recommendation,
)
from app.models.internal_state import StateDelta, StateOperation, EntityStatus, EntityRecord
from app.projector.state_projector import StateProjector
from app.ws.connection_manager import ConnectionManager

SETTINGS = Settings()
REPO_ROOT = Path(__file__).resolve().parents[3]
M4_DIR = REPO_ROOT / "Module 4"


class MockWebSocket:
    """Mock WebSocket for testing connection manager interactions."""

    def __init__(self) -> None:
        self.accept = AsyncMock()
        self.send_text = AsyncMock()
        self.sent_messages: list[dict] = []

        async def record_send(text: str) -> None:
            self.sent_messages.append(json.loads(text))

        self.send_text.side_effect = record_send


# ---------------------------------------------------------------------------
# 1. Service Unavailable & Graceful Air-Gapped Fallback
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_failure_upstream_service_unavailable_fallback():
    """Verify that when upstream daemons are unreachable, collector does not crash

    and successfully falls back to offline streams/fixtures.
    """
    bad_config = Settings(
        MODULE2_URL="http://127.0.0.1:59992",
        MODULE3_URL="http://127.0.0.1:59993",
        MODULE4_URL="http://127.0.0.1:59994",
    )
    projector = StateProjector()
    collector = UpstreamCollector(config=bad_config, projector=projector)

    summary = await collector.collect_all()

    # Verify no unhandled exceptions were raised and offline fallbacks were engaged
    assert summary["modules"]["module1"]["status"] == "CONNECTED"
    assert "OFFLINE" in summary["modules"]["module2"]["status"]
    assert "OFFLINE" in summary["modules"]["module3"]["status"]
    assert "OFFLINE" in summary["modules"]["module4"]["status"]

    # Operational state is successfully populated via fallback
    snapshot = projector.get_snapshot()
    assert len(snapshot.entities) == 21
    assert len(snapshot.alerts) == 1
    assert len(snapshot.recommendations) == 1


# ---------------------------------------------------------------------------
# 2. API Timeout Handling
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_failure_upstream_api_timeout():
    """Verify that HTTP timeout exceptions are handled safely without crashing."""
    projector = StateProjector()
    collector = UpstreamCollector(config=SETTINGS, projector=projector)

    # Mock httpx AsyncClient to simulate a network timeout
    with patch("httpx.AsyncClient.get", side_effect=httpx.TimeoutException("Connection timed out")):
        res_m2 = await collector.collect_module2()
        assert "OFFLINE" in res_m2["status"] or res_m2["status"] == "DISCONNECTED"
        assert res_m2["ingested_tracks"] >= 0

        res_m3 = await collector.collect_module3()
        assert "OFFLINE" in res_m3["status"] or res_m3["status"] == "DISCONNECTED"
        assert res_m3["ingested_alerts"] >= 0

        res_m4 = await collector.collect_module4()
        assert "OFFLINE" in res_m4["status"] or res_m4["status"] == "DISCONNECTED"
        assert res_m4["ingested_recommendations"] >= 0


# ---------------------------------------------------------------------------
# 3. Invalid Payloads & Rejection
# ---------------------------------------------------------------------------
def test_failure_invalid_payload_rejection():
    """Verify that invalid payloads (e.g., unauthorized actions, missing mandatory keys) are rejected."""
    # Module 4 Contract: Non-whitelisted malicious/unauthorized action must be rejected
    if str(M4_DIR) not in sys.path:
        sys.path.insert(0, str(M4_DIR))
    from services.approval.contracts import Recommendation

    with pytest.raises(ValueError, match="Invalid proposed_task"):
        Recommendation(
            recommendation_id="REC-BAD-001",
            alert_ids=["ALT-001"],
            proposed_task="execute autonomous airstrike",  # Malicious/unauthorized action!
            rationale="Invalid task",
            evidence_hash="sha256:111",
            policy_version="1.0.0",
            status="Pending Review",
            valid_until="2026-10-30T12:00:00Z",
        )

    # Module 3 Adapter: Missing mandatory alert_id raises KeyError
    bad_alert_dict = {
        "risk_level": "HIGH",
        "explanation": "Missing alert id",
    }
    with pytest.raises(KeyError, match="alert_id"):
        normalize_module3_alert(bad_alert_dict)

    # Module 4 Adapter: Missing mandatory recommendation_id raises KeyError
    bad_rec_dict = {
        "alert_ids": ["ALT-001"],
        "proposed_task": "inspect area",
    }
    with pytest.raises(KeyError, match="recommendation_id"):
        normalize_module4_recommendation(bad_rec_dict)


# ---------------------------------------------------------------------------
# 4. Missing Fields & Safe Defaults
# ---------------------------------------------------------------------------
def test_failure_missing_fields_defaults():
    """Verify that optional or missing non-critical fields apply safe defaults."""
    # Module 2 UnitEvent without confidence or region
    minimal_unit_evt = {
        "event_id": "evt-min-001",
        "track_id": "trk-min-001",
        "class": "vehicle",
    }
    entity = normalize_module2_event(minimal_unit_evt)
    assert entity.confidence == 1.0  # Safe default confidence applied
    assert entity.coordinates is None  # Safe missing coordinates
    assert entity.entity_type == "vehicle"

    # Module 3 DomainAlert without explanation or supporting event IDs
    minimal_alert = {
        "alert_id": "ALT-MIN-001",
    }
    alert = normalize_module3_alert(minimal_alert)
    assert alert.alert_id == "ALT-MIN-001"
    assert alert.risk_level == "MEDIUM"  # Safe default
    assert alert.supporting_entity_ids == []
    assert alert.missing_evidence == []


# ---------------------------------------------------------------------------
# 5. Duplicate Events & Deduplication
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_recovery_duplicate_events_deduplication():
    """Verify that repeated polls with duplicate payloads do not advance the stream

    version or create duplicate entities in the state projector.
    """
    projector = StateProjector()
    collector = UpstreamCollector(config=SETTINGS, projector=projector)

    # First run populates state
    await collector.collect_all()
    initial_version = projector.stream_version
    initial_entity_count = len(projector.get_snapshot().entities)
    assert initial_version > 0
    assert initial_entity_count == 21

    # Second run with identical data
    await collector.collect_all()
    second_version = projector.stream_version
    second_entity_count = len(projector.get_snapshot().entities)

    # Monotonic version and entity counts must remain strictly stable
    assert second_version == initial_version, f"Version advanced unnecessarily on duplicate poll: {initial_version} -> {second_version}"
    assert second_entity_count == initial_entity_count


# ---------------------------------------------------------------------------
# 6. Out-of-Order Events Handling
# ---------------------------------------------------------------------------
def test_recovery_out_of_order_events():
    """Verify that receiving an older timestamp after a newer one is handled safely."""
    projector = StateProjector()

    # Event 1 (Newer): T = 10:00:10
    delta_newer = StateDelta(
        delta_id="d-newer",
        from_version=0,
        to_version=1,
        entity_type="entity",
        entity_id="sensor-01",
        operation=StateOperation.UPSERT,
        timestamp="2026-10-30T10:00:10Z",
        payload_hash="sha256:newer",
        payload={
            "entity_id": "sensor-01",
            "entity_type": "sensor",
            "confidence": 1.0,
            "status": "ACTIVE",
            "last_observed_at": "2026-10-30T10:00:10Z",
        },
    )
    projector.apply_delta(delta_newer)
    assert projector.stream_version == 1

    # Event 2 (Older out-of-order timestamp): T = 10:00:01
    delta_older = StateDelta(
        delta_id="d-older",
        from_version=1,
        to_version=2,
        entity_type="entity",
        entity_id="sensor-01",
        operation=StateOperation.UPSERT,
        timestamp="2026-10-30T10:00:01Z",
        payload_hash="sha256:older",
        payload={
            "entity_id": "sensor-01",
            "entity_type": "sensor",
            "confidence": 0.9,
            "status": "ACTIVE",
            "last_observed_at": "2026-10-30T10:00:01Z",
        },
    )
    # Applying out-of-order delta must succeed cleanly without throwing exceptions
    projector.apply_delta(delta_older)
    assert projector.stream_version == 2
    assert projector.get_snapshot().entities["sensor-01"].confidence == 0.9


# ---------------------------------------------------------------------------
# 7. WebSocket Disconnection & Reconnection
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_recovery_websocket_disconnect_and_reconnect():
    """Verify that WebSocket disconnect cleans up active client count and reconnects cleanly."""
    projector = StateProjector()
    manager = ConnectionManager(projector=projector)

    ws1 = MockWebSocket()
    session1 = await manager.register(ws1, declared_client_version=0)
    assert manager.active_client_count == 1

    # Simulate abrupt disconnect using client_id
    await manager.unregister(session1.client_id)
    assert manager.active_client_count == 0

    # Simulate client reconnecting
    ws2 = MockWebSocket()
    session2 = await manager.register(ws2, declared_client_version=0)
    assert manager.active_client_count == 1
    assert session2.client_id != session1.client_id


# ---------------------------------------------------------------------------
# 8. Stream Version Mismatch & Server-Detected Gap Resynchronization
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_recovery_stream_version_mismatch_and_gap_resync():
    """Verify that when a client is too far behind the delta buffer, a SNAPSHOT_REQUIRED

    signal is emitted to force resynchronization.
    """
    projector = StateProjector()
    manager = ConnectionManager(projector=projector)
    ws = MockWebSocket()

    # Client registers at version 0
    session = await manager.register(ws, declared_client_version=0)
    ws.sent_messages.clear()

    # Server generates a delta that skips ahead (from 50 -> 51)
    gap_delta = StateDelta(
        delta_id="d-huge-gap",
        from_version=50,
        to_version=51,
        entity_type="entity",
        entity_id="sensor-gap",
        operation=StateOperation.UPSERT,
        timestamp="2026-10-30T10:05:00Z",
        payload_hash="sha256:hugegap",
        payload={},
    )
    await manager.broadcast_delta(gap_delta)

    # Server must detect gap and notify client that snapshot resync is required
    assert len(ws.sent_messages) == 1
    msg = ws.sent_messages[0]
    assert msg["type"] == "SNAPSHOT_REQUIRED"
    assert msg["reason"] == "SERVER_DETECTED_GAP"
    assert session.is_resyncing is True


# ---------------------------------------------------------------------------
# 9. Missing Evidence References Graceful Handling
# ---------------------------------------------------------------------------
def test_failure_missing_evidence_references():
    """Verify that entities or alerts with missing evidence hashes are handled safely."""
    alert_no_evidence = {
        "alert_id": "ALT-NO-EVID",
        "evidence_hash": None,
        "supporting_event_ids": [],
    }
    alert = normalize_module3_alert(alert_no_evidence)
    assert alert.alert_id == "ALT-NO-EVID"
    assert alert.evidence_hash is None
    assert alert.supporting_entity_ids == []

    # Recommendation with missing evidence hash
    rec_no_evidence = {
        "recommendation_id": "REC-NO-EVID",
        "alert_ids": ["ALT-NO-EVID"],
        "proposed_task": "dismiss alert",
        "rationale": "Dismissing alert with no evidence",
        "evidence_hash": None,
        "policy_version": "1.0.0",
        "status": "Pending Review",
        "valid_until": "2026-10-30T12:00:00Z",
    }
    # Should safely instantiate without crashing
    rec = normalize_module4_recommendation(rec_no_evidence)
    assert rec.recommendation_id == "REC-NO-EVID"
    assert rec.evidence_hash in ("", "None")


# ---------------------------------------------------------------------------
# 10. Stale Timestamps & Freshness Degradation Lifecycle
# ---------------------------------------------------------------------------
def test_failure_stale_timestamps_and_freshness_lifecycle():
    """Verify that FreshnessTracker transitions smoothly between FRESH, DEGRADED, and STALE,

    and handles malformed or null timestamps without crashing.
    """
    tracker = FreshnessTracker(degraded_threshold_seconds=10.0, offline_threshold_seconds=30.0)
    now = "2026-10-30T10:00:30Z"

    # Fresh timestamp (5s age <= 10s)
    t_fresh = "2026-10-30T10:00:25Z"
    assert tracker.evaluate(t_fresh, now) == FreshnessLevel.FRESH

    # Degraded timestamp (15s age, 10s < age <= 30s)
    t_degraded = "2026-10-30T10:00:15Z"
    assert tracker.evaluate(t_degraded, now) == FreshnessLevel.DEGRADED

    # Stale timestamp (40s age > 30s)
    t_stale = "2026-10-30T09:59:50Z"
    assert tracker.evaluate(t_stale, now) == FreshnessLevel.STALE

    # Malformed timestamp string must not throw exception, defaults to UNKNOWN
    assert tracker.evaluate("invalid-timestamp-format", now) == FreshnessLevel.UNKNOWN

    # None timestamp must not throw exception, defaults to UNKNOWN
    assert tracker.evaluate(None, now) == FreshnessLevel.UNKNOWN

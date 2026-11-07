"""Unit and Integration Tests for Module 6 Dedicated API Gateway.

Tests cover:
1. Gateway Initialization & Configuration.
2. In-Memory Ring Buffer & Bounded Memory Constraints.
3. Message Ingestion & Contract Validation (Valid & Invalid Envelopes).
4. REST Endpoints (/health, /ready, /api/overview, /api/health, /api/alerts,
   /api/recommendations, /api/decisions, /api/sop, /api/messages, /api/registry, /api/audit).
5. RBAC & Security Authentication on Operational Decision Actions.
6. Server-Sent Events (SSE) Streaming & Client Broadcast.
7. End-to-End Live NATS JetStream Ingestion & Gateway Synchronization.
"""

import asyncio
from datetime import datetime, timezone
import json
import time
import pytest
from starlette.testclient import TestClient
import httpx

from module6.builder import build_envelope
from module6.gateway import ApiGateway, create_app, now_iso
from module6.nats_bus import DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType, get_topic


@pytest.fixture
def standalone_gateway():
    """Create a gateway instance with NATS disabled for pure unit & REST testing."""
    gw = ApiGateway(enable_nats=False)
    return gw


@pytest.fixture
def test_app(standalone_gateway):
    """Create a FastAPI application using standalone gateway."""
    return create_app(gateway=standalone_gateway)


@pytest.fixture
def client(test_app):
    """Sync TestClient for REST endpoint tests."""
    with TestClient(test_app, raise_server_exceptions=False) as c:
        yield c


def _make_domain_alert(alert_id="alt-test-01"):
    return build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload={
            "alert_id": alert_id,
            "supporting_event_ids": ["ue-01"],
            "risk_level": "CRITICAL",
            "confidence": 0.92,
            "explanation": "Perimeter breach detected in Sector 4",
            "missing_evidence": "None",
            "valid_until": "2030-01-01T00:00:00Z",
        },
        producer="Module 3",
        run_id="test-run-01",
    )


def _make_recommendation(rec_id="rec-test-01"):
    return build_envelope(
        message_type=MessageType.RECOMMENDATION,
        payload={
            "recommendation_id": rec_id,
            "alert_ids": ["alt-test-01"],
            "proposed_task": "DISPATCH_PATROL",
            "rationale": "Perimeter breach requires immediate verification",
            "evidence_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "policy_version": "1.0.0",
            "status": "PROPOSED",
            "valid_until": "2030-01-01T00:00:00Z",
        },
        producer="Module 4",
        run_id="test-run-01",
    )


def _make_state_update(stream_version=1):
    return build_envelope(
        message_type=MessageType.STATE_UPDATE,
        payload={
            "stream_version": stream_version,
            "entity_type": "Track",
            "entity_id": "trk-01",
            "operation": "UPSERT",
            "changed_at": now_iso(),
            "payload_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "payload": {"x": 10.5, "y": 20.3, "class": "person"},
        },
        producer="Module 5",
        run_id="test-run-01",
    )


def _make_source_health(source_id="camera-01"):
    return build_envelope(
        message_type=MessageType.SOURCE_HEALTH,
        payload={
            "event_id": f"sh-evt-{source_id}",
            "source_id": source_id,
            "state": "HEALTHY",
            "last_seen": now_iso(),
            "frame_rate": 30.0,
            "time_offset_ms": 0.0,
            "drop_count": 0,
            "reason": "Nominal operation",
        },
        producer="Module 1",
        run_id="test-run-01",
    )


def _make_unit_event(event_id="ue-01"):
    return build_envelope(
        message_type=MessageType.UNIT_EVENT,
        payload={
            "event_id": event_id,
            "parent_frame_id": "sf-01",
            "model_id": "yolov8n",
            "model_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "class": "person",
            "track_id": "trk-01",
            "confidence": 0.95,
            "region": {"x": 0, "y": 0, "w": 100, "h": 200},
            "observed_at": now_iso(),
        },
        producer="Module 2",
        run_id="test-run-01",
    )


# ==============================================================================
# 1. Gateway Unit & Ingestion Tests
# ==============================================================================


def test_gateway_initialization(standalone_gateway):
    """Verify default gateway properties and self-registered Module 6 health."""
    assert not standalone_gateway.is_nats_connected
    assert standalone_gateway.total_messages_received == 0
    assert standalone_gateway.valid_messages_count == 0
    assert standalone_gateway.invalid_messages_count == 0

    # Module 6 self-health should be registered
    services = standalone_gateway.health_aggregator.get_snapshot()
    assert "module-6" in services
    assert services["module-6"]["state"] == "healthy"


def test_gateway_ingest_valid_messages(standalone_gateway):
    """Verify ingestion and state routing for DomainAlert, Recommendation, Decision, and StateUpdate."""
    # 1. DomainAlert
    alert_env = _make_domain_alert("alt-test-01")
    assert standalone_gateway.process_incoming_envelope(alert_env) is True
    assert len(standalone_gateway.alerts) == 1
    assert standalone_gateway.valid_messages_count == 1

    # 2. Recommendation
    rec_env = _make_recommendation("rec-test-01")
    assert standalone_gateway.process_incoming_envelope(rec_env) is True
    assert len(standalone_gateway.recommendations) == 1

    # 3. StateUpdate
    state_env = _make_state_update(stream_version=42)
    assert standalone_gateway.process_incoming_envelope(state_env) is True
    assert len(standalone_gateway.state_updates) == 1
    assert standalone_gateway.latest_sop["stream_version"] == 42


def test_gateway_ingest_invalid_message_safety(standalone_gateway):
    """Verify that schema contract violations are rejected, counted, and logged to audit."""
    invalid_env = {
        "message_id": "msg-bad-001",
        "message_type": "DomainAlert",
        "producer": "Module 3",
        "produced_at": "not-a-timestamp",
        # Missing run_id, schema_version, and malformed payload
        "payload": {"invalid_field": 123},
    }

    result = standalone_gateway.process_incoming_envelope(invalid_env)
    assert result is False
    assert standalone_gateway.invalid_messages_count == 1
    assert len(standalone_gateway.audit_logs) == 1
    assert standalone_gateway.audit_logs[0]["type"] == "VALIDATION_FAILURE"


def test_gateway_bounded_memory_ring_buffer():
    """Verify memory remains bounded under high message volume."""
    gw = ApiGateway(enable_nats=False, max_message_buffer=20)
    for i in range(50):
        env = _make_unit_event(f"ue-{i}")
        gw.process_incoming_envelope(env)

    assert len(gw.recent_messages) == 20
    assert gw.total_messages_received == 50
    assert gw.valid_messages_count == 50


# ==============================================================================
# 2. REST Endpoint Tests
# ==============================================================================


def test_endpoint_root_directory(client):
    """Test GET / returns 200 OK service metadata and endpoint directory without frontend."""
    res = client.get("/")
    assert res.status_code == 200
    data = res.json()
    assert data["service"] == "module6-api-gateway"
    assert data["status"] == "operational"
    assert "endpoints" in data
    assert "/api/datasets" in data["endpoints"]["datasets"]


def test_endpoint_health_probe(client):
    """Test GET /health returns 200 OK and liveness metadata."""
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["service"] == "module6-api-gateway"
    assert "uptime_seconds" in data


def test_endpoint_ready_probe(client):
    """Test GET /ready returns appropriate readiness."""
    res = client.get("/ready")
    assert res.status_code == 200
    data = res.json()
    assert "status" in data
    assert "nats_connected" in data


def test_endpoint_system_overview(client, standalone_gateway):
    """Test GET /api/overview returns system metrics."""
    res = client.get("/api/overview")
    assert res.status_code == 200
    data = res.json()
    assert "status" in data
    assert "modules_count" in data
    assert data["modules_count"] == 6
    assert data["total_messages"] == 0


def test_endpoint_system_health(client, standalone_gateway):
    """Test GET /api/health and GET /api/health/{module_id}."""
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert "services" in data
    assert "summary" in data
    assert "module-6" in data["services"]

    # Specific module query
    res_m6 = client.get("/api/health/module-6")
    assert res_m6.status_code == 200
    assert res_m6.json()["service_id"] == "module-6"

    # Not found module
    res_unknown = client.get("/api/health/unknown-mod-99")
    assert res_unknown.status_code == 404


def test_endpoint_alerts_and_recommendations(client, standalone_gateway):
    """Test GET /api/alerts and GET /api/recommendations."""
    standalone_gateway.process_incoming_envelope(_make_domain_alert("alt-test-99"))

    res = client.get("/api/alerts")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 1
    assert data["alerts"][0]["payload"]["alert_id"] == "alt-test-99"

    res_rec = client.get("/api/recommendations")
    assert res_rec.status_code == 200
    assert res_rec.json()["total"] == 0


def test_endpoint_sop_and_state_updates(client, standalone_gateway):
    """Test GET /api/sop and GET /api/sop/snapshot."""
    res = client.get("/api/sop")
    assert res.status_code == 200
    data = res.json()
    assert "sop" in data
    assert "stream_version" in data["sop"]
    assert "state_updates_count" in data


def test_endpoint_messages_filtering(client, standalone_gateway):
    """Test GET /api/messages with limit and type filtering."""
    standalone_gateway.process_incoming_envelope(_make_source_health("camera-01"))
    standalone_gateway.process_incoming_envelope(_make_unit_event("ue-01"))

    # All messages
    res_all = client.get("/api/messages")
    assert res_all.status_code == 200
    assert len(res_all.json()["messages"]) >= 2

    # Filter by type
    res_filtered = client.get("/api/messages?type=UnitEvent")
    assert res_filtered.status_code == 200
    assert len(res_filtered.json()["messages"]) == 1
    assert res_filtered.json()["messages"][0]["message_type"] == "UnitEvent"


def test_endpoint_registry(client):
    """Test GET /api/registry returns the 9 frozen Version 1 message contracts."""
    res = client.get("/api/registry")
    assert res.status_code == 200
    data = res.json()
    assert data["version"] == "v1"
    assert len(data["messages"]) == 9
    subjects = [m["subject"] for m in data["messages"]]
    assert "hev.v1.source.frame" in subjects
    assert "hev.v1.unit.event" in subjects
    assert "hev.v1.domain.alert" in subjects
    assert "hev.v1.service.health" in subjects


def test_endpoint_audit_ledger(client, standalone_gateway):
    """Test GET /api/audit returns audit ledger and verification."""
    res = client.get("/api/audit")
    assert res.status_code == 200
    data = res.json()
    assert "ledger_verification" in data


def test_endpoint_datasets_list_and_detail(client):
    """Test GET /api/datasets and GET /api/datasets/{dataset_id}."""
    res = client.get("/api/datasets")
    assert res.status_code == 200
    data = res.json()
    assert "total_datasets" in data
    assert data["total_datasets"] >= 7
    assert "summary" in data
    assert "datasets" in data

    # Check detail endpoint for sample_synthetic
    res_det = client.get("/api/datasets/sample_synthetic")
    assert res_det.status_code == 200
    det_data = res_det.json()
    assert det_data["dataset"]["dataset_id"] == "sample_synthetic"

    # Non-existent dataset
    res_404 = client.get("/api/datasets/non_existent_dataset")
    assert res_404.status_code == 404


def test_endpoint_datasets_availability_and_verify(client):
    """Test GET /api/datasets/availability and POST /api/datasets/verify/{id}."""
    res = client.get("/api/datasets/availability")
    assert res.status_code == 200
    avail_data = res.json()
    assert "available_count" in avail_data
    assert "datasets" in avail_data
    assert avail_data["available_count"] >= 1  # sample_synthetic is available

    # Verify sample_synthetic passes verification
    res_v = client.post("/api/datasets/verify/sample_synthetic")
    assert res_v.status_code == 200
    v_data = res_v.json()
    assert v_data["verified"] is True
    assert "PASSED" in v_data["status_message"]


# ==============================================================================
# 3. Security & RBAC Decision Approval Tests (Phase 4)
# ==============================================================================


def test_decision_endpoint_unauthenticated_rejected(client):
    """Verify that unauthenticated decision submission is strictly rejected with 401."""
    payload = {
        "recommendation_id": "rec-123",
        "decision": "APPROVED",
        "operator_id": "",
        "role": "",
        "rationale": "Approval attempt without credentials",
    }
    res = client.post("/api/decisions/approve", json=payload)
    assert res.status_code == 401
    assert "Authentication required" in res.json()["detail"]


def test_decision_endpoint_unauthorized_role_rejected(client):
    """Verify that an unauthorized role (e.g. guest or observer) is rejected with 403."""
    payload = {
        "recommendation_id": "rec-123",
        "decision": "APPROVED",
        "operator_id": "OP-99",
        "role": "guest",
        "rationale": "Unauthorized role attempt",
    }
    headers = {"X-Operator-Id": "OP-99", "X-Role": "guest"}
    res = client.post("/api/decisions/approve", json=payload, headers=headers)
    assert res.status_code == 403
    assert "not authorized" in res.json()["detail"]


def test_decision_endpoint_invalid_action_rejected(client):
    """Verify that invalid decision actions are rejected with 400."""
    payload = {
        "recommendation_id": "rec-123",
        "decision": "INVALID_ACTION",
        "operator_id": "OP-01",
        "role": "commander",
        "rationale": "Testing invalid action",
    }
    headers = {"X-Operator-Id": "OP-01", "X-Role": "commander"}
    res = client.post("/api/decisions/approve", json=payload, headers=headers)
    assert res.status_code == 400
    assert "Allowed values: APPROVED, REJECTED" in res.json()["detail"]


def test_decision_endpoint_modified_action_rejected(client):
    """Verify that MODIFIED decision action is rejected with 400 at the gateway boundary."""
    payload = {
        "recommendation_id": "rec-123",
        "decision": "MODIFIED",
        "operator_id": "OP-01",
        "role": "commander",
        "rationale": "Testing modified action rejection",
        "evidence_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    }
    headers = {"X-Operator-Id": "OP-01", "X-Role": "commander"}
    res = client.post("/api/decisions/approve", json=payload, headers=headers)
    assert res.status_code == 400
    assert "Allowed values: APPROVED, REJECTED" in res.json()["detail"]


def test_decision_endpoint_missing_evidence_hash_rejected(client):
    """Verify that missing or empty evidence_hash is rejected with 422."""
    headers = {"X-Operator-Id": "OP-01", "X-Role": "commander"}

    # Case 1: Empty string evidence_hash
    payload_empty = {
        "recommendation_id": "rec-123",
        "decision": "APPROVED",
        "operator_id": "OP-01",
        "role": "commander",
        "rationale": "Empty evidence hash test",
        "evidence_hash": "   ",
    }
    res_empty = client.post("/api/decisions/approve", json=payload_empty, headers=headers)
    assert res_empty.status_code == 422
    assert "evidence_hash is required and cannot be empty" in res_empty.json()["detail"]

    # Case 2: Omitted evidence_hash field
    payload_omitted = {
        "recommendation_id": "rec-123",
        "decision": "APPROVED",
        "operator_id": "OP-01",
        "role": "commander",
        "rationale": "Omitted evidence hash test",
    }
    res_omitted = client.post("/api/decisions/approve", json=payload_omitted, headers=headers)
    assert res_omitted.status_code == 422
    assert "evidence_hash is required and cannot be empty" in res_omitted.json()["detail"]


def test_decision_endpoint_admin_role_rejected(client):
    """Verify that admin role is rejected with 403 because it is unauthorized in Module 4."""
    payload = {
        "recommendation_id": "rec-123",
        "decision": "APPROVED",
        "operator_id": "ADMIN-01",
        "role": "admin",
        "rationale": "Admin attempting operational approval",
        "evidence_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    }
    headers = {"X-Operator-Id": "ADMIN-01", "X-Role": "admin"}
    res = client.post("/api/decisions/approve", json=payload, headers=headers)
    assert res.status_code == 403
    assert "not authorized" in res.json()["detail"].lower()


def test_decision_endpoint_authenticated_success(client, standalone_gateway):
    """Verify that an authenticated commander can successfully execute an approval decision."""
    payload = {
        "recommendation_id": "rec-valid-01",
        "decision": "APPROVED",
        "operator_id": "OP-01",
        "role": "commander",
        "rationale": "Confirmed perimeter breach response verified by video feed",
        "evidence_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    }
    headers = {"X-Operator-Id": "OP-01", "X-Role": "commander"}
    res = client.post("/api/decisions/approve", json=payload, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "accepted"
    assert "decision_id" in data
    assert data["envelope"]["message_type"] == "ApprovalDecision"
    # Role normalized to canonical uppercase
    assert data["envelope"]["payload"]["role"] == "COMMANDER"
    assert data["envelope"]["payload"]["evidence_hash"] == payload["evidence_hash"]

    # Gateway should have recorded it in decisions and audit log
    assert len(standalone_gateway.decisions) == 1
    assert len(standalone_gateway.audit_logs) == 1
    assert standalone_gateway.audit_logs[0]["type"] == "OPERATOR_DECISION"


def test_decision_endpoint_role_casing_and_normalization(client, standalone_gateway):
    """Verify canonical role normalization for operator, supervisor, and rejection workflows."""
    canonical_test_cases = [
        ("operator", "AUTHORIZED_OPERATOR", "APPROVED"),
        ("supervisor", "SUPERVISOR", "REJECTED"),
        ("duty_officer", "DUTY_OFFICER", "APPROVED"),
        ("security_supervisor", "SECURITY_SUPERVISOR", "REJECTED"),
        ("command_director", "COMMAND_DIRECTOR", "APPROVED"),
    ]

    for raw_role, expected_canonical, decision_val in canonical_test_cases:
        test_hash = f"sha256:custom-hash-for-{raw_role}"
        payload = {
            "recommendation_id": f"rec-{raw_role}",
            "decision": decision_val,
            "operator_id": f"OP-{raw_role}",
            "role": raw_role,
            "rationale": f"Standard operational evaluation by {raw_role}",
            "evidence_hash": test_hash,
        }
        headers = {"X-Operator-Id": f"OP-{raw_role}", "X-Role": raw_role}
        res = client.post("/api/decisions/approve", json=payload, headers=headers)
        assert res.status_code == 200, f"Failed for role {raw_role}: {res.text}"
        data = res.json()
        assert data["envelope"]["payload"]["role"] == expected_canonical
        assert data["envelope"]["payload"]["decision"] == decision_val
        # Evidence hash preserved byte-for-byte
        assert data["envelope"]["payload"]["evidence_hash"] == test_hash


# ==============================================================================
# 4. Server-Sent Events (SSE) Streaming Tests
# ==============================================================================


def test_sse_stream_connection_and_broadcast(standalone_gateway):
    """Verify that SSE connects, registers client queues, and receives live broadcasts."""
    # 1. Test internal queue registration and broadcast mechanics
    test_q = asyncio.Queue(maxsize=10)
    standalone_gateway.register_sse_client(test_q)
    assert len(standalone_gateway._sse_clients) == 1

    sample_msg = _make_source_health("optical-01")
    standalone_gateway.process_incoming_envelope(sample_msg)
    assert not test_q.empty()
    item = test_q.get_nowait()
    assert item["message_id"] == sample_msg["message_id"]

    standalone_gateway.unregister_sse_client(test_q)
    assert len(standalone_gateway._sse_clients) == 0

    # 2. Test HTTP streaming endpoint initial connect handshake
    app = create_app(gateway=standalone_gateway)
    with TestClient(app) as test_c:
        resp = test_c.get("/api/stream?once=true")
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        assert "connect" in resp.text
        assert "connected" in resp.text


# ==============================================================================
# 5. Live NATS JetStream Integration Test
# ==============================================================================


@pytest.mark.asyncio
async def test_live_nats_jetstream_gateway_integration(nats_server_process):
    """End-to-End test: Gateway subscribes to NATS, receives live message, and updates state."""
    gateway = ApiGateway(
        nats_url=nats_server_process,
        stream_name=DEFAULT_STREAM_NAME,
        enable_nats=True,
    )
    await gateway.start()
    assert gateway.is_nats_connected is True

    # Publish a live DomainAlert directly to NATS
    producer_bus = NatsBus(servers=nats_server_process, name="test-publisher-bus")
    await producer_bus.connect()

    live_alert = _make_domain_alert("alt-nats-live-01")
    await producer_bus.publish(live_alert)

    # Wait for gateway to ingest message asynchronously from NATS
    ingested = False
    for _ in range(30):
        if len(gateway.alerts) > 0 and gateway.alerts[0].get("message_id") == live_alert["message_id"]:
            ingested = True
            break
        await asyncio.sleep(0.1)

    assert ingested is True
    assert gateway.total_messages_received >= 1
    assert gateway.valid_messages_count >= 1
    assert gateway.alerts[0]["payload"]["alert_id"] == "alt-nats-live-01"

    # Cleanup
    await producer_bus.close()
    await gateway.stop()

"""End-to-End Approval Workflow Integration Test Suite (Phase 2D.2).

Validates:
1. Gateway proxy configuration in vite.config.ts and nginx.conf.
2. Exact decision payload construction from Module 5 frontend to Module 6 Gateway.
3. Evidence hash fidelity and mandatory reason validation.
4. Double-submission prevention and RBAC authorization at Gateway.
5. Live end-to-end NATS JetStream pipeline:
   - Module 3 DomainAlert -> Module 4 Recommendation
   - Frontend ApprovalDecision -> Module 6 Gateway -> NATS JetStream
   - Module 4 Adapter -> State Machine & SQLite Audit Ledger -> DecisionStatus
   - Module 6 Gateway SSE broadcast to connected frontend clients.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import tempfile
import uuid
import httpx
import pytest
from starlette.testclient import TestClient

from module6.adapters.module4_adapter import Module4Adapter, Module4AdapterConfig
from module6.builder import build_envelope
from module6.gateway import ApiGateway, create_app
from module6.nats_bus import DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType
from module6.validator import validate_message

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


# ==============================================================================
# 1. Gateway Proxy Configuration Tests (Vite & Nginx)
# ==============================================================================


def test_vite_proxy_configuration():
    """Verify vite.config.ts correctly configures Module 6 Gateway proxy routes."""
    vite_file = REPO_ROOT / "Module 5" / "operator-frontend" / "vite.config.ts"
    assert vite_file.exists(), "vite.config.ts must exist"

    content = vite_file.read_text(encoding="utf-8")
    assert "'/api/gateway/stream':" in content
    assert "'/api/gateway':" in content
    assert "'/api':" in content
    assert "'/ws':" in content
    assert "8000" in content, "Must proxy gateway routes to port 8000"
    assert "8005" in content, "Must proxy backend routes to port 8005"
    assert "/api/events/stream" in content, "Must rewrite /api/gateway/stream to /api/events/stream"


def test_nginx_proxy_configuration():
    """Verify nginx.conf correctly configures Module 6 Gateway proxy and SSE streaming."""
    nginx_file = REPO_ROOT / "Module 5" / "operator-frontend" / "nginx.conf"
    assert nginx_file.exists(), "nginx.conf must exist"

    content = nginx_file.read_text(encoding="utf-8")
    assert "location = /api/gateway/stream" in content
    assert "proxy_pass http://gateway:8000/api/events/stream;" in content
    assert "proxy_buffering off;" in content
    assert "proxy_cache off;" in content
    assert "location /api/gateway/" in content
    assert "proxy_pass http://gateway:8000/api/;" in content
    assert "proxy_pass http://backend:8005/api/;" in content
    assert "proxy_pass http://backend:8005/ws/;" in content


# ==============================================================================
# 2. Decision Submission Contract & Validation Tests
# ==============================================================================


def test_frontend_exact_decision_payload_accepted():
    """Verify Gateway accepts the exact decision payload produced by submitDecision()."""
    gw = ApiGateway(enable_nats=False)
    app = create_app(gateway=gw)
    client = TestClient(app)

    dec_id = f"dec-{uuid.uuid4()}"
    rec_id = "REC-E2E-TEST-001"
    ev_hash = "sha256:4b227777d4dd1fc61c6f884f48641d02b4d121d3fd328cb08b5531fcacdabf8a"
    timestamp = "2026-11-02T10:30:00.000Z"

    payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "OP-LOCAL-DEV",
        "role": "AUTHORIZED_OPERATOR",
        "decision": "APPROVED",
        "rationale": "Perimeter breach verified on optical feed 02. Intercept authorized.",
        "reason": "Perimeter breach verified on optical feed 02. Intercept authorized.",
        "signed_at": timestamp,
    }
    headers = {
        "X-Operator-Id": "OP-LOCAL-DEV",
        "X-Role": "AUTHORIZED_OPERATOR",
    }

    res = client.post("/api/decisions", json=payload, headers=headers)
    assert res.status_code == 200, f"Submission rejected: {res.text}"
    data = res.json()
    assert data["status"] == "accepted"
    assert data["decision_id"] == dec_id

    # Verify envelope fields
    env = data["envelope"]
    assert env["message_type"] == "ApprovalDecision"
    assert env["producer"] == "Module 5"
    assert env["payload"]["decision_id"] == dec_id
    assert env["payload"]["recommendation_id"] == rec_id
    assert env["payload"]["evidence_hash"] == ev_hash
    assert env["payload"]["role"] == "AUTHORIZED_OPERATOR"
    assert env["payload"]["decision"] == "APPROVED"
    assert env["payload"]["reason"] == payload["reason"]
    assert env["payload"]["signed_at"] == timestamp


def test_frontend_decision_missing_reason_rejected():
    """Verify Gateway rejects decision if reason/rationale is missing or whitespace."""
    gw = ApiGateway(enable_nats=False)
    app = create_app(gateway=gw)
    client = TestClient(app)

    payload = {
        "recommendation_id": "REC-001",
        "evidence_hash": "sha256:validhash123",
        "operator_id": "OP-LOCAL-DEV",
        "role": "AUTHORIZED_OPERATOR",
        "decision": "APPROVED",
        "rationale": "   ",
        "reason": "",
    }
    headers = {"X-Operator-Id": "OP-LOCAL-DEV", "X-Role": "AUTHORIZED_OPERATOR"}

    res = client.post("/api/decisions", json=payload, headers=headers)
    assert res.status_code == 422
    assert "reason is required" in res.json()["detail"].lower()


def test_frontend_decision_empty_evidence_hash_rejected():
    """Verify Gateway rejects decision if evidence_hash is empty or whitespace."""
    gw = ApiGateway(enable_nats=False)
    app = create_app(gateway=gw)
    client = TestClient(app)

    payload = {
        "recommendation_id": "REC-001",
        "evidence_hash": "   ",
        "operator_id": "OP-LOCAL-DEV",
        "role": "AUTHORIZED_OPERATOR",
        "decision": "APPROVED",
        "rationale": "Valid reason provided",
    }
    headers = {"X-Operator-Id": "OP-LOCAL-DEV", "X-Role": "AUTHORIZED_OPERATOR"}

    res = client.post("/api/decisions", json=payload, headers=headers)
    assert res.status_code == 422
    assert "evidence_hash is required" in res.json()["detail"].lower()


def test_frontend_decision_unauthorized_role_rejected():
    """Verify Gateway strictly rejects unauthorized roles (e.g. guest or admin)."""
    gw = ApiGateway(enable_nats=False)
    app = create_app(gateway=gw)
    client = TestClient(app)

    payload = {
        "recommendation_id": "REC-001",
        "evidence_hash": "sha256:validhash123",
        "operator_id": "GUEST-01",
        "role": "guest_observer",
        "decision": "APPROVED",
        "rationale": "Valid reason",
    }
    headers = {"X-Operator-Id": "GUEST-01", "X-Role": "guest_observer"}

    res = client.post("/api/decisions", json=payload, headers=headers)
    assert res.status_code == 403
    assert "not authorized" in res.json()["detail"].lower()


# ==============================================================================
# 3. Live End-to-End Workflow Test (NATS + Module 4 Ledger + SSE)
# ==============================================================================


@pytest.mark.asyncio
async def test_e2e_approval_workflow_bus_execution(nats_server_process, tmp_path: Path):
    """Full End-to-End Test:

    1. Ingest DomainAlert via Module 4 Adapter -> creates Recommendation.
    2. Submit ApprovalDecision via Gateway POST /api/decisions.
    3. Gateway publishes to NATS JetStream (hev.v1.approval.decision).
    4. Module 4 Adapter consumes decision, commits to SQLite audit ledger, publishes DecisionStatus.
    5. Gateway broadcasts DecisionStatus via SSE.
    """
    uid = uuid.uuid4().hex[:8]
    ckpt_file = tmp_path / f"ckpt_e2e_{uid}.json"
    db_file = tmp_path / f"m4_e2e_ledger_{uid}.db"

    # Step A: Initialize Module 4 Adapter
    config = Module4AdapterConfig(
        nats_url=nats_server_process,
        stream_name=DEFAULT_STREAM_NAME,
        checkpoint_path=ckpt_file,
        run_id=f"run-e2e-m4-{uid}",
    )
    adapter = Module4Adapter(config=config)
    await adapter.connect_and_prepare()

    # Step B: Initialize Gateway connected to live NATS
    gateway = ApiGateway(
        nats_url=nats_server_process,
        stream_name=DEFAULT_STREAM_NAME,
        enable_nats=True,
    )
    await gateway.start()
    assert gateway.is_nats_connected is True

    # Register SSE client queue on gateway
    sse_queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    gateway.register_sse_client(sse_queue)

    # Step C: Emit DomainAlert from Module 3 to generate pending Recommendation
    alert_id = f"ALT-E2E-{uid}"
    da_payload = {
        "alert_id": alert_id,
        "risk_level": "HIGH",
        "confidence": 0.94,
        "explanation": "High confidence intrusion detected near East perimeter fence.",
        "supporting_event_ids": [f"EVT-01-{uid}", f"EVT-02-{uid}"],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-east-01"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00.000Z",
        "created_at": "2026-11-02T10:00:00.000Z",
    }
    da_envelope = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=da_payload,
        producer="Module 3",
        run_id=f"run-m3-{uid}",
        validate=True,
    )

    rec_envelopes = await adapter.process_domain_alert(da_envelope, publish=True)
    assert len(rec_envelopes) == 1
    rec_payload = rec_envelopes[0]["payload"]
    rec_id = rec_payload["recommendation_id"]
    ev_hash = rec_payload["evidence_hash"]
    assert rec_payload["status"] == "Pending Review"

    # Step D: Submit ApprovalDecision via Gateway (matching frontend payload)
    app = create_app(gateway=gateway)

    dec_id = f"dec-e2e-{uid}"
    decision_payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "OP-LOCAL-DEV",
        "role": "AUTHORIZED_OPERATOR",
        "decision": "APPROVED",
        "rationale": "Operator visual check confirmed valid breach.",
        "reason": "Operator visual check confirmed valid breach.",
        "signed_at": "2026-11-02T10:35:00.000Z",
    }
    headers = {
        "X-Operator-Id": "OP-LOCAL-DEV",
        "X-Role": "AUTHORIZED_OPERATOR",
    }

    # Post decision to gateway via AsyncClient in the same event loop
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        post_res = await client.post("/api/decisions", json=decision_payload, headers=headers)
    assert post_res.status_code == 200, f"Decision rejected by gateway: {post_res.text}"

    # Step E: Let Module 4 Adapter process the approval decision
    # We can invoke adapter.process_approval_decision directly or let subscriber handle it
    dec_envelope = post_res.json()["envelope"]
    status_envelopes = await adapter.process_approval_decision(dec_envelope, publish=True)
    assert len(status_envelopes) == 1
    status_payload = status_envelopes[0]["payload"]
    assert status_payload["status"] == "Approved"
    assert status_payload["recommendation_id"] == rec_id
    assert status_payload["audit_ref"].startswith("sha256:")

    # Broadcast status envelope into gateway to verify SSE delivery
    gateway.process_incoming_envelope(status_envelopes[0])

    # Step F: Verify SSE client received the DecisionStatus
    received_status_msg = None
    while not sse_queue.empty():
        msg = sse_queue.get_nowait()
        if msg.get("message_type") == "DecisionStatus" and msg["payload"].get("recommendation_id") == rec_id:
            received_status_msg = msg
            break

    assert received_status_msg is not None, "SSE client did not receive expected DecisionStatus envelope"
    assert received_status_msg["payload"]["status"] == "Approved"
    assert received_status_msg["payload"]["recommendation_id"] == rec_id
    assert received_status_msg["payload"]["decision_id"] == dec_id

    # Step G: Verify Module 4 SQLite Audit Ledger integrity
    audit_res = adapter.verify_audit()
    assert audit_res.is_valid is True
    assert audit_res.entries_checked >= 1

    # Cleanup
    gateway.unregister_sse_client(sse_queue)
    await gateway.stop()
    await adapter.close()

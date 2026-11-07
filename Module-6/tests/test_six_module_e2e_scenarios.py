"""Full Six-Module System Integration & Functional Verification Test Suite (Phase 2E).

Systematically executes and validates all 9 required integration scenarios across
Modules 1, 2, 3, 4, 5, and 6:
  1. Normal successful processing (M1 -> M2 -> M3 -> M4 -> M5 -> M6)
  2. Invalid or incomplete input rejection
  3. Duplicate event suppression & replay prevention
  4. Downstream module unavailable handling
  5. Unauthorized operator decision rejection
  6. Rejected recommendation workflow
  7. Approved recommendation workflow
  8. Data / schema mismatch rejection
  9. Interruption recovery and restart resilience
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import time
from typing import Any, Dict, List, Optional
import uuid

import httpx
import pytest

from module6.adapters.module1_adapter import Module1Adapter, Module1AdapterConfig
from module6.adapters.module2_adapter import Module2Adapter, Module2AdapterConfig, sha256_of_file
from module6.adapters.module3_adapter import Module3Adapter, Module3AdapterConfig
from module6.adapters.module4_adapter import Module4Adapter, Module4AdapterConfig, now_iso
from module6.adapters.module5_adapter import Module5Adapter, Module5AdapterConfig
from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.gateway import ApiGateway, create_app
from module6.health_aggregator import HealthAggregator
from module6.nats_bus import DEFAULT_STREAM_NAME, NatsBus
from module6.registry import MessageType, get_topic, list_topics
from module6.validator import validate_message

from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
from services.approval.contracts import RecommendationStatus


REPO_ROOT = Path(__file__).resolve().parent.parent.parent
M1_DIR = REPO_ROOT / "Module 1"
M2_DIR = REPO_ROOT / "Module 2"
M3_DIR = REPO_ROOT / "Module-3"
M4_DIR = REPO_ROOT / "Module 4"
M5_DIR = REPO_ROOT / "Module 5"
M6_DIR = REPO_ROOT / "Module-6"


def _sample_frame_image() -> Path:
    """Return an authoritative test frame image present in the repository."""
    p = M2_DIR / "data" / "frames" / "cam-tabletop-photo" / "000000.jpg"
    if not p.exists():
        p = M2_DIR / "data" / "tabletop_lab_scene.jpg"
    assert p.exists(), f"Sample frame image not found at {p}"
    return p


# ==============================================================================
# SCENARIO 1: Normal Successful Processing (M1 -> M2 -> M3 -> M4 -> M5 -> M6)
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_1_normal_successful_processing(nats_server_process, tmp_path: Path):
    """Scenario 1: End-to-end processing through all 6 modules with live NATS JetStream."""
    uid = uuid.uuid4().hex[:8]
    frame_img = _sample_frame_image()
    frame_hash = sha256_of_file(frame_img)
    source_id = "cam-tabletop-photo"

    # 1. Setup live NATS bus
    bus = NatsBus(servers=nats_server_process, name=f"sc1-bus-{uid}")
    await bus.connect()
    await bus.ensure_stream(DEFAULT_STREAM_NAME)

    # 2. Setup Module 4 Adapter
    m4_ckpt = tmp_path / f"m4_ckpt_sc1_{uid}.json"
    m4_config = Module4AdapterConfig(
        nats_url=nats_server_process,
        stream_name=DEFAULT_STREAM_NAME,
        checkpoint_path=m4_ckpt,
        run_id=f"run-sc1-m4-{uid}",
    )
    adapter_m4 = Module4Adapter(config=m4_config, bus=bus)
    await adapter_m4.connect_and_prepare()

    # 3. Setup Gateway with SSE
    gateway = ApiGateway(nats_url=nats_server_process, stream_name=DEFAULT_STREAM_NAME, enable_nats=True)
    await gateway.start()
    sse_q: asyncio.Queue = asyncio.Queue(maxsize=50)
    gateway.register_sse_client(sse_q)

    # 4. MODULE 1: Produce SourceFrame & SourceHealth
    frame_event_id = str(uuid.uuid4())
    source_frame_payload = {
        "event_id": frame_event_id,
        "source_id": source_id,
        "captured_at": now_iso(),
        "received_at": now_iso(),
        "frame_ref": str(frame_img.relative_to(REPO_ROOT)),
        "sequence": 1,
        "checksum": frame_hash,
        "authorization_status": "authorized",
        "schema_version": "1.0.0",
    }
    m1_frame_env = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=source_frame_payload,
        producer="Module 1",
        run_id=f"run-sc1-{uid}",
        validate=True,
    )
    await bus.publish(m1_frame_env)

    # 5. MODULE 2: Unit AI Detection & Tracking
    adapter_m2 = Module2Adapter(
        config=Module2AdapterConfig(nats_url=nats_server_process, stream_name=DEFAULT_STREAM_NAME),
        bus=bus,
    )
    unit_events = await adapter_m2.process_source_frame(m1_frame_env, publish=True)
    assert len(unit_events) >= 1, "Module 2 must detect objects in sample frame"
    ue = unit_events[0]["payload"]
    assert ue["parent_frame_id"] == frame_event_id, "Parent frame ID must link to SourceFrame"
    assert "class" in ue and "confidence" in ue

    # 6. MODULE 3: Domain Fusion & Risk Scoring
    adapter_m3 = Module3Adapter(
        config=Module3AdapterConfig(nats_url=nats_server_process, stream_name=DEFAULT_STREAM_NAME),
        bus=bus,
    )
    alerts = await adapter_m3.process_unit_event(unit_events[0], publish=True)
    assert len(alerts) >= 1, "Module 3 must generate DomainAlert from UnitEvent"
    alert = alerts[0]["payload"]
    assert alert["alert_id"]
    assert alert["risk_level"] in ("LOW", "MEDIUM", "HIGH", "CRITICAL")
    assert alert["evidence_hash"].startswith("sha256:")
    assert frame_event_id in alert["supporting_event_ids"] or ue["event_id"] in alert["supporting_event_ids"]

    # 7. MODULE 4: Recommendation Generation (Pending Review)
    recs = await adapter_m4.process_domain_alert(alerts[0], publish=True)
    assert len(recs) == 1, "Module 4 must generate a Recommendation proposal"
    rec = recs[0]["payload"]
    rec_id = rec["recommendation_id"]
    ev_hash = rec["evidence_hash"]
    assert rec["status"] == "Pending Review", "Recommendation must be non-executable proposal"
    assert rec["evidence_hash"].startswith("sha256:")
    assert alert["evidence_hash"] in rec.get("upstream_evidence_hashes", [alert["evidence_hash"]])

    # Ingest recommendation into gateway
    gateway.process_incoming_envelope(recs[0])
    assert len(gateway.recommendations) >= 1

    # 8. MODULE 5 & 6: Operator Submits Approval via Gateway REST
    app = create_app(gateway=gateway)
    dec_id = f"dec-sc1-{uid}"
    decision_payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "OP-LOCAL-DEV",
        "role": "AUTHORIZED_OPERATOR",
        "decision": "APPROVED",
        "rationale": "Field perimeter breach visual verification confirmed.",
        "reason": "Field perimeter breach visual verification confirmed.",
        "signed_at": now_iso(),
    }
    headers = {"X-Operator-Id": "OP-LOCAL-DEV", "X-Role": "AUTHORIZED_OPERATOR"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post("/api/decisions", json=decision_payload, headers=headers)
        assert res.status_code == 200
        dec_env = res.json()["envelope"]

    # 9. MODULE 4: Process Approval Decision & Commit Audit Ledger
    status_envs = await adapter_m4.process_approval_decision(dec_env, publish=True)
    assert len(status_envs) == 1
    status_payload = status_envs[0]["payload"]
    assert status_payload["status"] == "Approved"
    assert status_payload["recommendation_id"] == rec_id
    assert status_payload["audit_ref"].startswith("sha256:")

    # Broadcast to SSE
    gateway.process_incoming_envelope(status_envs[0])

    # 10. Verify SSE Reception
    received_status = None
    while not sse_q.empty():
        msg = sse_q.get_nowait()
        if msg.get("message_type") == "DecisionStatus" and msg["payload"].get("recommendation_id") == rec_id:
            received_status = msg
            break
    assert received_status is not None
    assert received_status["payload"]["status"] == "Approved"

    # 11. Verify Cryptographic Audit Ledger
    audit_res = adapter_m4.verify_audit()
    assert audit_res.is_valid is True
    assert audit_res.entries_checked >= 1

    # Cleanup
    gateway.unregister_sse_client(sse_q)
    await gateway.stop()
    await adapter_m4.close()
    await adapter_m3.close()
    await adapter_m2.close()
    await bus.close()


# ==============================================================================
# SCENARIO 2: Invalid or Incomplete Input Rejection
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_2_invalid_or_incomplete_input(nats_server_process, tmp_path: Path):
    """Scenario 2: Gateway and Adapters strictly reject invalid or missing inputs."""
    uid = uuid.uuid4().hex[:8]

    # Test 2.1: DomainAlert missing required alert_id
    config = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=tmp_path / f"ckpt_sc2_{uid}.json",
    )
    adapter_m4 = Module4Adapter(config=config)
    malformed_alert_payload = {
        "alert_id": "",  # Empty
        "risk_level": "HIGH",
    }
    res = await adapter_m4.process_domain_alert(malformed_alert_payload, publish=False)
    assert res == [], "Malformed alert without alert_id must be rejected"
    assert adapter_m4.telemetry.malformed_messages >= 1

    # Test 2.2: Gateway rejects decision with missing mandatory reason
    gateway = ApiGateway(enable_nats=False)
    app = create_app(gateway=gateway)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Empty reason
        r1 = await client.post(
            "/api/decisions",
            json={
                "recommendation_id": "REC-001",
                "evidence_hash": "sha256:abcd",
                "decision": "APPROVED",
                "reason": "   ",  # Whitespace only
            },
            headers={"X-Operator-Id": "OP-1", "X-Role": "AUTHORIZED_OPERATOR"},
        )
        assert r1.status_code == 422
        assert "reason" in r1.text.lower() or "rationale" in r1.text.lower()

        # Missing evidence hash
        r2 = await client.post(
            "/api/decisions",
            json={
                "recommendation_id": "REC-001",
                "evidence_hash": "",
                "decision": "APPROVED",
                "reason": "Valid reason provided",
            },
            headers={"X-Operator-Id": "OP-1", "X-Role": "AUTHORIZED_OPERATOR"},
        )
        assert r2.status_code == 422
        assert "evidence_hash" in r2.text.lower()

    await adapter_m4.close()


# ==============================================================================
# SCENARIO 3: Duplicate Event Suppression & Replay Prevention
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_3_duplicate_event_suppression(nats_server_process, tmp_path: Path):
    """Scenario 3: Deduplication gate detects duplicate events and prevents replays."""
    uid = uuid.uuid4().hex[:8]
    config = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=tmp_path / f"ckpt_sc3_{uid}.json",
    )
    adapter = Module4Adapter(config=config)

    alert_id = f"ALT-DEDUP-{uid}"
    da_payload = {
        "alert_id": alert_id,
        "risk_level": "MEDIUM",
        "confidence": 0.85,
        "explanation": "Medium threat observed.",
        "supporting_event_ids": [f"EVT-{uid}"],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-01"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00Z",
        "created_at": now_iso(),
    }
    da_env = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=da_payload,
        producer="Module 3",
        run_id=f"run-sc3-{uid}",
        validate=True,
    )

    # First delivery: processed successfully
    recs_first = await adapter.process_domain_alert(da_env, publish=False)
    assert len(recs_first) == 1
    assert adapter.telemetry.processed_domain_alerts == 1

    # Second delivery with exact same alert_id and message_id: must be dropped
    recs_second = await adapter.process_domain_alert(da_env, publish=False)
    assert recs_second == [], "Duplicate DomainAlert must be dropped by deduplication gate"
    assert adapter.telemetry.duplicate_events_skipped == 1
    assert adapter.telemetry.processed_domain_alerts == 1

    # Replay Prevention on Decisions:
    rec_payload = recs_first[0]["payload"]
    dec_payload = {
        "decision_id": f"DEC-REPLAY-{uid}",
        "recommendation_id": rec_payload["recommendation_id"],
        "evidence_hash": rec_payload["evidence_hash"],
        "operator_id": "OP-DEV",
        "role": "AUTHORIZED_OPERATOR",
        "decision": "APPROVED",
        "reason": "First valid decision.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id=f"run-sc3-{uid}",
        validate=True,
    )

    # 1. First decision succeeds
    status_first = await adapter.process_approval_decision(dec_env, publish=False)
    assert len(status_first) == 1
    assert status_first[0]["payload"]["status"] == "Approved"

    # 2. Replay of decision on already terminal recommendation: duplicate skipped or rejected
    status_second = await adapter.process_approval_decision(dec_env, publish=False)
    assert status_second == [] or status_second[0]["payload"]["status"] == "Rejected"

    await adapter.close()


# ==============================================================================
# SCENARIO 4: Downstream Module Unavailable Handling
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_4_downstream_module_unavailable(nats_server_process):
    """Scenario 4: Graceful handling and HTTP 502 when publishing fails, and Module 5 isolation."""
    # 4.1 Test Module 5 graceful handling when Module 4 is unavailable
    m5_adapter = Module5Adapter(
        config=Module5AdapterConfig(nats_url=nats_server_process)
    )
    health_details = m5_adapter.get_health_details()
    assert health_details["module4_status"] == "PENDING_MODULE_4_UNAVAILABLE"
    assert health_details["stream_version"] >= 0

    # 4.2 Test Gateway returns HTTP 502 Bad Gateway if NATS publishing encounters an error
    class FailingNatsBus:
        is_connected = True
        async def publish(self, envelope):
            raise ConnectionError("NATS broker unavailable")

    gw = ApiGateway(enable_nats=False)
    gw.bus = FailingNatsBus()
    gw._nats_connected = True

    app = create_app(gateway=gw)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/decisions",
            json={
                "decision_id": "DEC-OFFLINE-01",
                "recommendation_id": "REC-OFFLINE-01",
                "evidence_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                "operator_id": "OP-1",
                "role": "AUTHORIZED_OPERATOR",
                "decision": "APPROVED",
                "reason": "Valid operational rationale.",
                "signed_at": now_iso(),
            },
            headers={"X-Operator-Id": "OP-1", "X-Role": "AUTHORIZED_OPERATOR"},
        )
        assert res.status_code == 502, f"Expected 502 Bad Gateway when downstream publish fails, got {res.status_code}"
        assert "failed to publish decision" in res.json()["detail"].lower()

    await m5_adapter.close()


# ==============================================================================
# SCENARIO 5: Unauthorized Decision Rejection
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_5_unauthorized_decision_rejected(nats_server_process, tmp_path: Path):
    """Scenario 5: Unauthorized operator role is strictly rejected and recorded in audit ledger."""
    uid = uuid.uuid4().hex[:8]
    config = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=tmp_path / f"ckpt_sc5_{uid}.json",
    )
    adapter = Module4Adapter(config=config)

    # Ingest a valid alert first
    da_payload = {
        "alert_id": f"ALT-AUTH-{uid}",
        "risk_level": "HIGH",
        "confidence": 0.90,
        "explanation": "Security breach suspected.",
        "supporting_event_ids": [f"EVT-AUTH-{uid}"],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-01"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00Z",
        "created_at": now_iso(),
    }
    da_env = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=da_payload,
        producer="Module 3",
        run_id=f"run-sc5-{uid}",
        validate=True,
    )
    recs = await adapter.process_domain_alert(da_env, publish=False)
    rec_payload = recs[0]["payload"]

    # Submit decision as unauthorized role (READ_ONLY_OBSERVER)
    dec_unauth = {
        "decision_id": f"DEC-UNAUTH-{uid}",
        "recommendation_id": rec_payload["recommendation_id"],
        "evidence_hash": rec_payload["evidence_hash"],
        "operator_id": "observer-01",
        "role": "READ_ONLY_OBSERVER",
        "decision": "APPROVED",
        "reason": "Observer attempted unauthorized approval.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_unauth,
        producer="Module 5",
        run_id=f"run-sc5-{uid}",
        validate=True,
    )

    statuses = await adapter.process_approval_decision(dec_env, publish=False)
    assert len(statuses) == 1
    stat = statuses[0]["payload"]
    assert stat["status"] == "Rejected", "Unauthorized attempt must produce Rejected status"
    assert "not permitted" in stat["reason"].lower() or "authorization failed" in stat["reason"].lower()
    assert adapter.telemetry.unauthorized_attempts >= 1

    # Verify audit ledger recorded the rejection
    audit_res = adapter.verify_audit()
    assert audit_res.is_valid is True

    await adapter.close()


# ==============================================================================
# SCENARIO 6: Rejected Recommendation Flow
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_6_rejected_recommendation_flow(nats_server_process, tmp_path: Path):
    """Scenario 6: Operator issues a valid REJECTED decision with operational reason."""
    uid = uuid.uuid4().hex[:8]
    config = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=tmp_path / f"ckpt_sc6_{uid}.json",
    )
    adapter = Module4Adapter(config=config)

    # Ingest alert
    da_payload = {
        "alert_id": f"ALT-REJ-{uid}",
        "risk_level": "MEDIUM",
        "confidence": 0.70,
        "explanation": "Potential false alarm on sensor 2.",
        "supporting_event_ids": [f"EVT-REJ-{uid}"],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-02"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00Z",
        "created_at": now_iso(),
    }
    da_env = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=da_payload,
        producer="Module 3",
        run_id=f"run-sc6-{uid}",
        validate=True,
    )
    recs = await adapter.process_domain_alert(da_env, publish=False)
    rec_payload = recs[0]["payload"]

    # Submit REJECTED decision
    dec_rej = {
        "decision_id": f"DEC-REJ-{uid}",
        "recommendation_id": rec_payload["recommendation_id"],
        "evidence_hash": rec_payload["evidence_hash"],
        "operator_id": "duty-supervisor-01",
        "role": "SUPERVISOR",
        "decision": "REJECTED",
        "reason": "Operator confirmed false positive caused by sudden lighting shift.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_rej,
        producer="Module 5",
        run_id=f"run-sc6-{uid}",
        validate=True,
    )

    statuses = await adapter.process_approval_decision(dec_env, publish=False)
    assert len(statuses) == 1
    stat = statuses[0]["payload"]
    assert stat["status"] == "Rejected"
    assert stat["decision_id"] == dec_rej["decision_id"]
    assert stat["audit_ref"].startswith("sha256:")

    # Verify recommendation in service state is marked rejected
    rec_obj = adapter.service._recommendations[rec_payload["recommendation_id"]]
    assert rec_obj.status == RecommendationStatus.REJECTED

    # Verify audit chain integrity
    audit_res = adapter.verify_audit()
    assert audit_res.is_valid is True

    await adapter.close()


# ==============================================================================
# SCENARIO 7: Approved Recommendation Flow
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_7_approved_recommendation_flow(nats_server_process, tmp_path: Path):
    """Scenario 7: Operator issues a valid APPROVED decision with operational reason."""
    uid = uuid.uuid4().hex[:8]
    config = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=tmp_path / f"ckpt_sc7_{uid}.json",
    )
    adapter = Module4Adapter(config=config)

    # Ingest alert
    da_payload = {
        "alert_id": f"ALT-APP-{uid}",
        "risk_level": "CRITICAL",
        "confidence": 0.98,
        "explanation": "Critical breach confirmed at North Gate.",
        "supporting_event_ids": [f"EVT-APP-{uid}"],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-north-01"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00Z",
        "created_at": now_iso(),
    }
    da_env = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=da_payload,
        producer="Module 3",
        run_id=f"run-sc7-{uid}",
        validate=True,
    )
    recs = await adapter.process_domain_alert(da_env, publish=False)
    rec_payload = recs[0]["payload"]

    # Submit APPROVED decision
    dec_app = {
        "decision_id": f"DEC-APP-{uid}",
        "recommendation_id": rec_payload["recommendation_id"],
        "evidence_hash": rec_payload["evidence_hash"],
        "operator_id": "commander-alpha",
        "role": "COMMANDER",
        "decision": "APPROVED",
        "reason": "Patrol dispatch approved following visual CCTV verification.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_app,
        producer="Module 5",
        run_id=f"run-sc7-{uid}",
        validate=True,
    )

    statuses = await adapter.process_approval_decision(dec_env, publish=False)
    assert len(statuses) == 1
    stat = statuses[0]["payload"]
    assert stat["status"] == "Approved"
    assert stat["decision_id"] == dec_app["decision_id"]
    assert stat["audit_ref"].startswith("sha256:")

    # Verify recommendation in service state is marked approved
    rec_obj = adapter.service._recommendations[rec_payload["recommendation_id"]]
    assert rec_obj.status == RecommendationStatus.APPROVED

    # Verify audit chain integrity
    audit_res = adapter.verify_audit()
    assert audit_res.is_valid is True

    await adapter.close()


# ==============================================================================
# SCENARIO 8: Data / Schema Mismatch Rejection
# ==============================================================================

def test_scenario_8_data_schema_mismatch_rejected():
    """Scenario 8: Envelopes with mismatched types, invalid versions, or illegal subjects are rejected."""
    # Test 8.1: Empty supporting_event_ids array violates minItems: 1
    invalid_alert_payload = {
        "alert_id": "ALT-INVALID-01",
        "risk_level": "HIGH",
        "confidence": 0.99,
        "explanation": "Invalid alert with empty supporting events",
        "supporting_event_ids": [],  # Violates minItems: 1
        "contradicting_event_ids": [],
        "participating_sources": ["cam-1"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00Z",
        "created_at": now_iso(),
    }
    env1 = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=invalid_alert_payload,
        producer="Module 3",
        run_id="run-sc8-01",
        validate=False,
    )
    is_valid, errors = validate_message(env1, raise_on_error=False)
    assert is_valid is False
    assert any("supporting_event_ids" in str(e) for e in errors)

    # Test 8.2: Confidence is string instead of number
    invalid_confidence_payload = dict(invalid_alert_payload)
    invalid_confidence_payload["supporting_event_ids"] = ["evt-1"]
    invalid_confidence_payload["confidence"] = "ninety-nine-percent"
    env2 = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=invalid_confidence_payload,
        producer="Module 3",
        run_id="run-sc8-02",
        validate=False,
    )
    is_valid2, errors2 = validate_message(env2, raise_on_error=False)
    assert is_valid2 is False
    assert any("confidence" in str(e) for e in errors2)

    # Test 8.3: Missing required envelope metadata
    broken_envelope = {
        "message_id": str(uuid.uuid4()),
        # missing schema_version, producer, produced_at, message_type
        "payload": {},
    }
    is_valid3, errors3 = validate_message(broken_envelope, raise_on_error=False)
    assert is_valid3 is False
    assert len(errors3) >= 1


# ==============================================================================
# SCENARIO 9: Interruption Recovery & Restart Resilience
# ==============================================================================

@pytest.mark.asyncio
async def test_scenario_9_interruption_recovery_and_restart(nats_server_process, tmp_path: Path):
    """Scenario 9: Adapter persists checkpoint and ledger, restarts cleanly, and avoids duplicate execution."""
    uid = uuid.uuid4().hex[:8]
    ckpt_file = tmp_path / f"ckpt_restart_{uid}.json"

    # Instance 1: Process initial alert
    config1 = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=ckpt_file,
        run_id=f"run-restart-1-{uid}",
    )
    adapter1 = Module4Adapter(config=config1)

    alert_id = f"ALT-RESTART-{uid}"
    da_payload = {
        "alert_id": alert_id,
        "risk_level": "HIGH",
        "confidence": 0.91,
        "explanation": "High threat before interruption.",
        "supporting_event_ids": [f"EVT-RES-{uid}"],
        "contradicting_event_ids": [],
        "participating_sources": ["cam-01"],
        "missing_evidence": [],
        "valid_until": "2030-01-01T00:00:00Z",
        "created_at": now_iso(),
    }
    da_env = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=da_payload,
        producer="Module 3",
        run_id=f"run-restart-1-{uid}",
        validate=True,
    )

    recs1 = await adapter1.process_domain_alert(da_env, publish=False)
    assert len(recs1) == 1
    rec_id = recs1[0]["payload"]["recommendation_id"]

    # Explicitly save checkpoint and close (simulating graceful/managed restart)
    adapter1._save_checkpoint()
    await adapter1.close()

    assert ckpt_file.exists(), "Checkpoint file must be persisted to disk"

    # Instance 2: Start new adapter using identical checkpoint file
    config2 = Module4AdapterConfig(
        nats_url=nats_server_process,
        checkpoint_path=ckpt_file,
        run_id=f"run-restart-2-{uid}",
    )
    adapter2 = Module4Adapter(config=config2)

    # Verify restored state
    assert len(adapter2.service._recommendations) >= 1
    assert rec_id in adapter2.service._recommendations
    assert alert_id in adapter2._processed_event_ids

    # Re-sending the same DomainAlert must be dropped as duplicate
    recs_replayed = await adapter2.process_domain_alert(da_env, publish=False)
    assert recs_replayed == [], "Replayed alert must be suppressed by restored deduplication set"
    assert adapter2.telemetry.duplicate_events_skipped == 1

    # Audit ledger verification on restored state
    audit_res = adapter2.verify_audit()
    assert audit_res.is_valid is True

    await adapter2.close()

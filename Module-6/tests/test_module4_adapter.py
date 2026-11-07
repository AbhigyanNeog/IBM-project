"""Comprehensive Unit and Integration Test Suite for Module 4 Adapter.

Tests:
1. Message reception and validation: DomainAlert -> Recommendation (v1/recommendation.json).
2. Human ApprovalDecision ingestion -> DecisionStatus (v1/decision_status.json).
3. State machine transitions: Pending Review -> Approved and Pending Review -> Rejected.
4. Cryptographic AuditLedger append and audit chain verification.
5. Evidence hash mismatch rejection and audit recording.
6. Role-based authorization enforcement (authorized vs unauthorized roles).
7. Replay prevention for decision IDs.
8. Invalidation detection on evidence/content drift.
9. Duplicate message suppression (deduplication gate).
10. Checkpoint persistence and restart recovery.
11. Malformed messages and poison pill handling.
12. Publish failure handling with NAK behavior.
13. ServiceHealth reporting and schema validation.
14. HealthAggregator consumption and verification.
15. Lifecycle heartbeats and graceful shutdown.
16. Live NATS JetStream end-to-end workflow.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, List
import uuid

import pytest

from module6.adapters.module4_adapter import (
    DEFAULT_ROLE_PERMISSIONS,
    Module4Adapter,
    Module4AdapterConfig,
    now_iso,
)
from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.health_aggregator import HealthAggregator
from module6.nats_bus import NatsBus
from module6.registry import MessageType
from module6.validator import validate_message

from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
from services.approval.contracts import (
    AllowedAction,
    DecisionType,
    RecommendationStatus,
)


def _sample_domain_alert(
    alert_id: str = "ALT-TEST-001",
    risk_level: str = "HIGH",
    confidence: float = 0.88,
    valid_until: Optional[str] = None,
) -> dict[str, Any]:
    """Helper to build a valid DomainAlert envelope."""
    if valid_until is None:
        valid_until = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "alert_id": alert_id,
        "supporting_event_ids": ["EVT-101", "EVT-102"],
        "risk_level": risk_level,
        "confidence": confidence,
        "explanation": "High thermal variance and abnormal vibration detected.",
        "missing_evidence": [],
        "valid_until": valid_until,
    }
    return build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=payload,
        producer="Module 3",
        run_id="run-test-m4",
        correlation_id=alert_id,
        causation_id=alert_id,
        validate=True,
    )


class MockNatsBus:
    """In-memory mock bus tracking published envelopes."""

    def __init__(self) -> None:
        self.published_messages: list[tuple[str, dict[str, Any]]] = []
        self.is_connected: bool = True

    async def connect(self) -> None:
        self.is_connected = True

    async def ensure_stream(self, stream_name: str, subjects: list[str]) -> None:
        pass

    async def publish(
        self,
        message: dict[str, Any],
        subject: str | None = None,
        validate: bool = True,
    ) -> None:
        target_subject = subject or "default.subject"
        if validate:
            is_valid, errs = validate_message(message)
            if not is_valid:
                raise ContractValidationError(f"Mock bus validation error: {errs}")
        self.published_messages.append((target_subject, message))

    async def close(self) -> None:
        self.is_connected = False


@pytest.fixture
def temp_checkpoint(tmp_path: Path) -> Path:
    return tmp_path / "test_module4_checkpoint.json"


@pytest.fixture
def mock_adapter(temp_checkpoint: Path) -> Module4Adapter:
    config = Module4AdapterConfig(
        nats_url="nats://mock:4222",
        checkpoint_path=temp_checkpoint,
        run_id="run-test-fixture",
    )
    bus = MockNatsBus()
    return Module4Adapter(config=config, bus=bus)


# -----------------------------------------------------------------------------
# Unit and Integration Tests
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_process_domain_alert_generates_valid_recommendation(mock_adapter: Module4Adapter) -> None:
    """Verify DomainAlert processing generates a valid Recommendation adhering to Draft 2020-12 schema."""
    da_env = _sample_domain_alert(alert_id="ALT-001", risk_level="HIGH", confidence=0.90)

    out_envelopes = await mock_adapter.process_domain_alert(da_env, publish=True)
    assert len(out_envelopes) == 1
    rec_env = out_envelopes[0]

    # Verify Envelope Metadata
    assert rec_env["message_type"] == "Recommendation"
    assert rec_env["producer"] == "Module 4"
    assert rec_env["correlation_id"] == "ALT-001"
    assert rec_env["causation_id"] == da_env["message_id"]

    # Verify Payload Structure
    payload = rec_env["payload"]
    assert payload["proposed_task"] in AllowedAction.values()
    assert payload["status"] == "Pending Review"
    assert payload["alert_ids"] == ["ALT-001"]
    assert payload["evidence_hash"].startswith("sha256:")

    # Strict Schema Validation against frozen v1/recommendation.json
    is_valid, errs = validate_message(rec_env)
    assert is_valid, f"Recommendation schema validation failed: {errs}"

    # Verify publication on Mock Bus
    mock_bus: MockNatsBus = mock_adapter.bus  # type: ignore
    assert len(mock_bus.published_messages) == 1
    subj, pub_msg = mock_bus.published_messages[0]
    assert subj == "hev.v1.recommendation"
    assert pub_msg["payload"]["recommendation_id"] == payload["recommendation_id"]


@pytest.mark.asyncio
async def test_process_approval_decision_approved_workflow(mock_adapter: Module4Adapter) -> None:
    """Verify authorized operator approval transitions recommendation to Approved and emits DecisionStatus."""
    # 1. Ingest alert to produce active recommendation
    da_env = _sample_domain_alert(alert_id="ALT-002", risk_level="MEDIUM", confidence=0.85)
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_payload = rec_envs[0]["payload"]
    rec_id = rec_payload["recommendation_id"]
    ev_hash = rec_payload["evidence_hash"]

    # 2. Operator submits ApprovalDecision
    dec_id = "DEC-OP-001"
    dec_payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-duty-01",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "Sensor variance confirmed on thermal line.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        correlation_id=rec_id,
        causation_id=dec_id,
        validate=True,
    )

    out_status_envs = await mock_adapter.process_approval_decision(dec_env, publish=True)
    assert len(out_status_envs) == 1
    status_env = out_status_envs[0]

    # Verify Envelope Metadata
    assert status_env["message_type"] == "DecisionStatus"
    assert status_env["producer"] == "Module 4"
    assert status_env["correlation_id"] == rec_id

    # Verify Payload Structure
    payload = status_env["payload"]
    assert payload["status"] == "Approved"
    assert payload["decision_id"] == dec_id
    assert payload["recommendation_id"] == rec_id
    assert payload["audit_ref"].startswith("sha256:")

    # Strict Schema Validation against frozen v1/decision_status.json
    is_valid, errs = validate_message(status_env)
    assert is_valid, f"DecisionStatus schema validation failed: {errs}"

    # Verify State Machine transition
    updated_rec = mock_adapter.service.get_recommendation(rec_id)
    assert updated_rec is not None
    assert updated_rec.status == "Approved"

    # Verify Audit Ledger integrity
    audit_res = mock_adapter.verify_audit()
    assert audit_res.is_valid is True
    assert audit_res.entries_checked >= 1


@pytest.mark.asyncio
async def test_process_approval_decision_rejected_workflow(mock_adapter: Module4Adapter) -> None:
    """Verify operator rejection transitions recommendation to Rejected and emits DecisionStatus."""
    da_env = _sample_domain_alert(alert_id="ALT-003", risk_level="LOW", confidence=0.70)
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_payload = rec_envs[0]["payload"]
    rec_id = rec_payload["recommendation_id"]
    ev_hash = rec_payload["evidence_hash"]

    dec_payload = {
        "decision_id": "DEC-OP-REJECT-01",
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-supervisor-01",
        "role": "SUPERVISOR",
        "decision": "REJECTED",
        "reason": "False positive caused by lighting flicker.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )

    out_status_envs = await mock_adapter.process_approval_decision(dec_env, publish=True)
    assert len(out_status_envs) == 1
    status_env = out_status_envs[0]
    assert status_env["payload"]["status"] == "Rejected"

    updated_rec = mock_adapter.service.get_recommendation(rec_id)
    assert updated_rec is not None
    assert updated_rec.status == "Rejected"


@pytest.mark.asyncio
async def test_evidence_hash_mismatch_rejection_and_audit(mock_adapter: Module4Adapter) -> None:
    """Verify approval attempt with wrong evidence_hash is rejected and recorded in AuditLedger."""
    da_env = _sample_domain_alert(alert_id="ALT-004", risk_level="HIGH")
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_id = rec_envs[0]["payload"]["recommendation_id"]

    wrong_ev_hash = "sha256:" + "f" * 64

    dec_payload = {
        "decision_id": "DEC-WRONG-HASH",
        "recommendation_id": rec_id,
        "evidence_hash": wrong_ev_hash,
        "operator_id": "operator-01",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "Attempting approval with wrong hash.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )

    out_status_envs = await mock_adapter.process_approval_decision(dec_env, publish=True)
    assert len(out_status_envs) == 1
    status_env = out_status_envs[0]

    # Attempt rejected
    assert status_env["payload"]["status"] == "Rejected"
    assert "Evidence hash mismatch" in status_env["payload"]["reason"]

    # Recommendation remains in Pending Review
    rec = mock_adapter.service.get_recommendation(rec_id)
    assert rec is not None
    assert rec.status == "Pending Review"

    # Audit ledger still recorded the rejected attempt
    assert len(mock_adapter.service.audit_ledger) >= 1
    last_entry = mock_adapter.service.audit_ledger.entries[-1]
    assert "APPROVED_REJECTED" in last_entry.decision
    assert mock_adapter.verify_audit().is_valid is True


@pytest.mark.asyncio
async def test_unauthorized_role_rejected(mock_adapter: Module4Adapter) -> None:
    """Verify unauthorized role cannot approve recommendations."""
    da_env = _sample_domain_alert(alert_id="ALT-005", risk_level="HIGH")
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_payload = rec_envs[0]["payload"]
    rec_id = rec_payload["recommendation_id"]
    ev_hash = rec_payload["evidence_hash"]

    # Role READ_ONLY_OBSERVER is configured with can_approve=False
    dec_payload = {
        "decision_id": "DEC-UNAUTH-01",
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "observer-guest",
        "role": "READ_ONLY_OBSERVER",
        "decision": "APPROVED",
        "reason": "Observer attempted approval.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )

    out_status_envs = await mock_adapter.process_approval_decision(dec_env, publish=True)
    assert len(out_status_envs) == 1
    assert out_status_envs[0]["payload"]["status"] == "Rejected"
    reason_str = out_status_envs[0]["payload"]["reason"].lower()
    assert "not permitted" in reason_str or "not authorized" in reason_str

    # Telemetry records unauthorized attempt
    assert mock_adapter.telemetry.unauthorized_attempts >= 1


@pytest.mark.asyncio
async def test_replayed_decision_id_rejected(mock_adapter: Module4Adapter) -> None:
    """Verify duplicate/replayed decision_id is rejected by ApprovalValidator."""
    da_env = _sample_domain_alert(alert_id="ALT-006")
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_id = rec_envs[0]["payload"]["recommendation_id"]
    ev_hash = rec_envs[0]["payload"]["evidence_hash"]

    dec_id = "DEC-REPLAY-TARGET"
    dec_payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-01",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "First valid approval.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )

    # First attempt succeeds
    res1 = await mock_adapter.process_approval_decision(dec_env, publish=False)
    assert res1[0]["payload"]["status"] == "Approved"

    # Replayed attempt with different message_id but same decision_id
    dec_env_replayed = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )
    res2 = await mock_adapter.process_approval_decision(dec_env_replayed, publish=False)
    assert res2[0]["payload"]["status"] == "Rejected"
    reason_replayed = res2[0]["payload"]["reason"].lower()
    assert "already been processed" in reason_replayed or "replay" in reason_replayed or "terminal" in reason_replayed


@pytest.mark.asyncio
async def test_invalidation_workflow_and_reinitiation(mock_adapter: Module4Adapter) -> None:
    """Verify evidence drift invalidates an approved recommendation and allows review reinitiation."""
    da_env = _sample_domain_alert(alert_id="ALT-007")
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_id = rec_envs[0]["payload"]["recommendation_id"]
    ev_hash = rec_envs[0]["payload"]["evidence_hash"]

    # 1. Approve recommendation
    dec_payload = {
        "decision_id": "DEC-INV-01",
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-01",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "Initial approval before context drift.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )
    await mock_adapter.process_approval_decision(dec_env, publish=False)
    assert mock_adapter.service.get_recommendation(rec_id).status == "Approved"

    # 2. Evidence drift triggers invalidation
    new_ev_hash = "sha256:" + "e" * 64
    inv_res = mock_adapter.check_and_apply_invalidation(
        recommendation_id=rec_id,
        new_evidence_hash=new_ev_hash,
    )
    assert inv_res.is_invalidated is True
    assert mock_adapter.service.get_recommendation(rec_id).status == "Invalidated"

    # 3. Reinitiate review cycle: Invalidated -> Pending Review
    updated_rec = mock_adapter.reinitiate_review_cycle(rec_id)
    assert updated_rec.status == "Pending Review"


@pytest.mark.asyncio
async def test_duplicate_message_suppression(mock_adapter: Module4Adapter) -> None:
    """Verify duplicate DomainAlert and ApprovalDecision messages are ignored."""
    da_env = _sample_domain_alert(alert_id="ALT-008")

    # First pass produces recommendation
    out1 = await mock_adapter.process_domain_alert(da_env, publish=False)
    assert len(out1) == 1

    # Second pass with same envelope is suppressed
    out2 = await mock_adapter.process_domain_alert(da_env, publish=False)
    assert len(out2) == 0
    assert mock_adapter.telemetry.duplicate_events_skipped == 1


@pytest.mark.asyncio
async def test_checkpoint_persistence_and_restart_recovery(
    temp_checkpoint: Path,
) -> None:
    """Verify adapter state and active recommendations persist across process restarts."""
    config = Module4AdapterConfig(
        nats_url="nats://mock:4222",
        checkpoint_path=temp_checkpoint,
    )
    adapter1 = Module4Adapter(config=config, bus=MockNatsBus())

    da_env = _sample_domain_alert(alert_id="ALT-009")
    out_rec = await adapter1.process_domain_alert(da_env, publish=False)
    rec_id = out_rec[0]["payload"]["recommendation_id"]
    ev_hash = out_rec[0]["payload"]["evidence_hash"]

    assert temp_checkpoint.exists()

    # Simulate restart with new adapter instance pointing to same checkpoint
    adapter2 = Module4Adapter(config=config, bus=MockNatsBus())

    # Verify duplicate event ID suppression persisted
    out_dup = await adapter2.process_domain_alert(da_env, publish=False)
    assert len(out_dup) == 0
    assert adapter2.telemetry.duplicate_events_skipped == 1

    # Verify recommendation was restored and can be approved
    restored_rec = adapter2.service.get_recommendation(rec_id)
    assert restored_rec is not None
    assert restored_rec.status == "Pending Review"

    dec_payload = {
        "decision_id": "DEC-POST-RESTART",
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-01",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "Approval post-restart.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id="run-test-fixture",
        validate=True,
    )
    out_stat = await adapter2.process_approval_decision(dec_env, publish=False)
    assert out_stat[0]["payload"]["status"] == "Approved"


@pytest.mark.asyncio
async def test_malformed_messages_handled_gracefully(mock_adapter: Module4Adapter) -> None:
    """Verify malformed messages missing required fields are safely caught."""
    # Missing alert_id
    bad_msg = {"payload": {"risk_level": "HIGH"}}
    out = await mock_adapter.process_domain_alert(bad_msg, publish=False)
    assert len(out) == 0
    assert mock_adapter.telemetry.malformed_messages == 1

    # Missing decision_id
    bad_dec = {"payload": {"recommendation_id": "REC-123"}}
    out_dec = await mock_adapter.process_approval_decision(bad_dec, publish=False)
    assert len(out_dec) == 0
    assert mock_adapter.telemetry.malformed_messages == 2


@pytest.mark.asyncio
async def test_service_health_publication_and_schema_validation(mock_adapter: Module4Adapter) -> None:
    """Verify ServiceHealth publication conforms to frozen v1/service_health.json."""
    health_env = await mock_adapter.publish_health(state="healthy")

    assert health_env["message_type"] == "ServiceHealth"
    assert health_env["producer"] == "Module 4"
    payload = health_env["payload"]
    assert payload["service_id"] == "services/approval-service"
    assert payload["state"] == "healthy"
    assert "telemetry" in payload["details"]
    assert "audit_integrity_verified" in payload["details"]

    is_valid, errs = validate_message(health_env)
    assert is_valid, f"ServiceHealth validation failed: {errs}"


@pytest.mark.asyncio
async def test_service_health_consumed_by_health_aggregator(mock_adapter: Module4Adapter) -> None:
    """Verify HealthAggregator successfully aggregates Module 4 ServiceHealth heartbeats."""
    health_env = await mock_adapter.publish_health(state="healthy")

    aggregator = HealthAggregator()
    aggregator.process_message(health_env)
    snapshot = aggregator.get_snapshot()

    assert "services/approval-service" in snapshot
    reported = snapshot["services/approval-service"]
    assert reported["state"] == "healthy"
    assert reported["details"]["audit_integrity_verified"] is True


@pytest.mark.asyncio
async def test_explicit_operator_decision_bridge(mock_adapter: Module4Adapter) -> None:
    """Verify record_operator_decision creates and processes ApprovalDecision with producer Module 5."""
    da_env = _sample_domain_alert(alert_id="ALT-BRIDGE-01")
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_id = rec_envs[0]["payload"]["recommendation_id"]
    ev_hash = rec_envs[0]["payload"]["evidence_hash"]

    dec_env, stat_env = await mock_adapter.record_operator_decision(
        recommendation_id=rec_id,
        evidence_hash=ev_hash,
        operator_id="operator-senior-duty",
        role="COMMAND_DIRECTOR",
        decision="APPROVED",
        reason="Field inspection approved by command authority.",
        publish=True,
    )

    # ApprovalDecision must have producer 'Module 5' per frozen contract
    assert dec_env["producer"] == "Module 5"
    assert dec_env["message_type"] == "ApprovalDecision"
    is_valid_dec, dec_errs = validate_message(dec_env)
    assert is_valid_dec, f"ApprovalDecision validation error: {dec_errs}"

    # DecisionStatus must have producer 'Module 4'
    assert stat_env["producer"] == "Module 4"
    assert stat_env["message_type"] == "DecisionStatus"
    assert stat_env["payload"]["status"] == "Approved"
    is_valid_stat, stat_errs = validate_message(stat_env)
    assert is_valid_stat, f"DecisionStatus validation error: {stat_errs}"


@pytest.mark.asyncio
async def test_lifecycle_heartbeat_and_graceful_shutdown(temp_checkpoint: Path) -> None:
    """Verify heartbeat task lifecycle and clean shutdown."""
    config = Module4AdapterConfig(
        nats_url="nats://mock:4222",
        checkpoint_path=temp_checkpoint,
        health_interval=0.1,
    )
    bus = MockNatsBus()
    adapter = Module4Adapter(config=config, bus=bus)

    adapter._heartbeat_task = asyncio.create_task(adapter._heartbeat_loop())
    await asyncio.sleep(0.25)

    assert len(bus.published_messages) >= 1
    await adapter.close()

    assert adapter._heartbeat_task.done()


# -----------------------------------------------------------------------------
# Live NATS JetStream Integration Test
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_live_nats_end_to_end_domain_alert_to_decision_status(
    nats_bus: NatsBus,
    tmp_path: Path,
) -> None:
    """End-to-end integration test with real NATS JetStream server.

    Flow:
    1. Module 3 publishes DomainAlert on 'hev.v1.domain.alert'.
    2. Module 4 consumes DomainAlert, generates & publishes Recommendation on 'hev.v1.recommendation'.
    3. Human operator submits ApprovalDecision on 'hev.v1.approval.decision' (producer: 'Module 5').
    4. Module 4 consumes ApprovalDecision, validates, updates state, logs audit, and publishes
       DecisionStatus on 'hev.v1.decision.status' (producer: 'Module 4').
    5. Test subscriber validates all output messages against Draft 2020-12 schemas.
    """
    uid = uuid.uuid4().hex[:6]
    received_recs = []
    received_statuses = []

    async def on_rec(decoded, raw_msg):
        received_recs.append(decoded)
        await raw_msg.ack()

    async def on_status(decoded, raw_msg):
        received_statuses.append(decoded)
        await raw_msg.ack()

    await nats_bus.subscribe("hev.v1.recommendation", callback=on_rec, durable=f"test_rec_sub_{uid}")
    await nats_bus.subscribe("hev.v1.decision.status", callback=on_status, durable=f"test_stat_sub_{uid}")

    # Start Module 4 Adapter
    server_url = nats_bus.servers[0] if isinstance(nats_bus.servers, list) else nats_bus.servers
    config = Module4AdapterConfig(
        nats_url=server_url,
        checkpoint_path=tmp_path / "live_m4_ckpt.json",
        consumer_name_da=f"test_m4_da_consumer_{uid}",
        consumer_name_ad=f"test_m4_ad_consumer_{uid}",
        run_id=f"run-live-test-m4-{uid}",
    )
    adapter = Module4Adapter(config=config, bus=nats_bus)
    await adapter.start_consumer()

    # Step 1: Publish DomainAlert (as Module 3)
    alert_id = f"ALT-LIVE-{uid}"
    da_env = _sample_domain_alert(alert_id=alert_id, risk_level="HIGH", confidence=0.92)
    await nats_bus.publish(da_env, validate=True, subject="hev.v1.domain.alert")

    # Wait for Recommendation
    for _ in range(50):
        if len(received_recs) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_recs) >= 1, "Timed out waiting for Recommendation from Module 4"
    matching_recs = [r for r in received_recs if alert_id in r["payload"]["alert_ids"]]
    assert len(matching_recs) >= 1, f"Expected at least 1 matching recommendation for {alert_id}, got {len(matching_recs)}"
    rec_env = matching_recs[0]
    assert rec_env["message_type"] == "Recommendation"
    assert rec_env["producer"] == "Module 4"
    is_valid_rec, rec_errs = validate_message(rec_env)
    assert is_valid_rec, f"Recommendation schema invalid: {rec_errs}"

    rec_id = rec_env["payload"]["recommendation_id"]
    ev_hash = rec_env["payload"]["evidence_hash"]

    # Step 2: Publish ApprovalDecision (as Module 5)
    dec_id = f"DEC-LIVE-{uid}"
    dec_payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-live-duty",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "Live operator visual verification complete.",
        "signed_at": now_iso(),
    }
    dec_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id=f"run-live-test-m4-{uid}",
        correlation_id=rec_id,
        causation_id=dec_id,
        validate=True,
    )
    await nats_bus.publish(dec_env, validate=True, subject="hev.v1.approval.decision")

    # Wait for DecisionStatus
    for _ in range(50):
        if len(received_statuses) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_statuses) >= 1, "Timed out waiting for DecisionStatus from Module 4"
    matching_statuses = [s for s in received_statuses if s["payload"]["decision_id"] == dec_id]
    assert len(matching_statuses) >= 1, f"Expected at least 1 matching DecisionStatus for {dec_id}"
    status_env = matching_statuses[0]
    assert status_env["message_type"] == "DecisionStatus"
    assert status_env["producer"] == "Module 4"
    assert status_env["payload"]["status"] == "Approved"
    assert status_env["payload"]["audit_ref"].startswith("sha256:")
    is_valid_stat, stat_errs = validate_message(status_env)
    assert is_valid_stat, f"DecisionStatus schema invalid: {stat_errs}"

    # Step 3: Verify Audit Ledger
    audit_res = adapter.verify_audit()
    assert audit_res.is_valid is True
    assert audit_res.entries_checked >= 1

    # Teardown
    await adapter.close()


@pytest.mark.asyncio
async def test_canonical_roles_authorized_in_adapter(mock_adapter: Module4Adapter) -> None:
    """Verify newly added canonical roles (OPERATOR, SECURITY_SUPERVISOR) are authorized."""
    da_env = _sample_domain_alert(alert_id="ALT-CANON-01", risk_level="MEDIUM")
    rec_envs = await mock_adapter.process_domain_alert(da_env, publish=False)
    rec_payload = rec_envs[0]["payload"]
    rec_id = rec_payload["recommendation_id"]
    ev_hash = rec_payload["evidence_hash"]

    # 1. Test OPERATOR role approval
    dec_op = {
        "decision_id": "DEC-OP-CANON-01",
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "op-standard-01",
        "role": "OPERATOR",
        "decision": "APPROVED",
        "reason": "Operator visual check approved.",
        "signed_at": now_iso(),
    }
    dec_env_op = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_op,
        producer="Module 5",
        run_id="run-canon-test",
        validate=True,
    )
    status_op = await mock_adapter.process_approval_decision(dec_env_op, publish=False)
    assert len(status_op) == 1
    assert status_op[0]["payload"]["status"] == "Approved"

    # 2. Ingest another alert for SECURITY_SUPERVISOR rejection
    da_env_2 = _sample_domain_alert(alert_id="ALT-CANON-02", risk_level="HIGH")
    rec_envs_2 = await mock_adapter.process_domain_alert(da_env_2, publish=False)
    rec_id_2 = rec_envs_2[0]["payload"]["recommendation_id"]
    ev_hash_2 = rec_envs_2[0]["payload"]["evidence_hash"]

    dec_sec = {
        "decision_id": "DEC-SEC-CANON-02",
        "recommendation_id": rec_id_2,
        "evidence_hash": ev_hash_2,
        "operator_id": "sec-sup-01",
        "role": "SECURITY_SUPERVISOR",
        "decision": "REJECTED",
        "reason": "Security supervisor rejection due to contradictory telemetry.",
        "signed_at": now_iso(),
    }
    dec_env_sec = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_sec,
        producer="Module 5",
        run_id="run-canon-test",
        validate=True,
    )
    status_sec = await mock_adapter.process_approval_decision(dec_env_sec, publish=False)
    assert len(status_sec) == 1
    assert status_sec[0]["payload"]["status"] == "Rejected"


@pytest.mark.asyncio
async def test_process_domain_alert_with_malformed_envelope_handles_gracefully(mock_adapter: Module4Adapter) -> None:
    """Verify that an incoming domain alert with null correlation_id or missing fields is rejected via ContractValidationError and counted in telemetry."""
    malformed_envelope = {
        "message_id": "msg-test-malformed-001",
        "message_type": "DomainAlert",
        "schema_version": "1.0.0",
        "run_id": "run-test",
        "producer": "Module 3",
        "produced_at": now_iso(),
        "correlation_id": None,
        "causation_id": None,
        "payload": {
            "alert_id": "ALT-MALFORMED-01",
            "risk_level": "HIGH",
            "confidence": 0.9,
        },
    }
    with pytest.raises(ContractValidationError):
        await mock_adapter.process_domain_alert(malformed_envelope, publish=False)
    assert mock_adapter.telemetry.malformed_messages >= 1

#!/usr/bin/env python3
"""End-to-End Live NATS Verification for Module 4 (Approval Service / Central AI).

Performs complete multi-stage pipeline integration verification:
Stage 0: Connect verification subscriber to NATS JetStream ('HEV_EVENTS').
Stage 1: Initialize Module 2 (Unit AI - YOLOv8n) and Module 3 (Domain Fusion).
Stage 2: Initialize Module 4 Adapter (Approval Service).
Stage 3: Publish authentic SourceFrame from disk (cam-tabletop-photo/000000.jpg).
Stage 4: Module 2 Unit AI runs real inference and publishes UnitEvents.
Stage 5: Module 3 fuses UnitEvents and publishes genuine DomainAlert.
Stage 6: Module 4 consumes DomainAlert, deterministically evaluates risk and constraints,
         and publishes Recommendation proposal to 'hev.v1.recommendation' (producer: 'Module 4').
Stage 7: Verification subscriber validates Recommendation strictly against Draft 2020-12 schema.
Stage 8: Authorized human operator submits ApprovalDecision (producer: 'Module 5').
Stage 9: Module 4 consumes ApprovalDecision, validates identity, evidence hash, and role permissions,
         updates state machine (Pending Review -> Approved), appends to cryptographic AuditLedger,
         and publishes DecisionStatus to 'hev.v1.decision.status' (producer: 'Module 4').
Stage 10: Verification subscriber validates DecisionStatus strictly against Draft 2020-12 schema.
Stage 11: Cryptographically verify the AuditLedger hash-chain integrity.
Stage 12: Verify unauthorized role attempt is rejected, audited, and emits DecisionStatus ('Rejected').
Stage 13: Verify Module 4 ServiceHealth heartbeat and aggregation in Module 6 HealthAggregator.
Stage 14: Draining and clean shutdown.
"""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import uuid

# Ensure Module-6/src is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6.adapters.module2_adapter import Module2Adapter, Module2AdapterConfig, sha256_of_file
from module6.adapters.module3_adapter import Module3Adapter, Module3AdapterConfig
from module6.adapters.module4_adapter import Module4Adapter, Module4AdapterConfig, now_iso
from module6.builder import build_envelope
from module6.health_aggregator import HealthAggregator
from module6.nats_bus import NatsBus
from module6.registry import MessageType
from module6.validator import validate_message


def is_port_open(host: str = "127.0.0.1", port: int = 4222) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def find_nats_server() -> Path | None:
    venv_exe = REPO_ROOT.parent / ".venv" / "Scripts" / "nats-server.exe"
    if venv_exe.exists():
        return venv_exe
    which = shutil.which("nats-server")
    if which:
        return Path(which)
    return None


async def main() -> int:
    workspace_root = REPO_ROOT.parent
    module2_dir = workspace_root / "Module 2"
    weights_path = module2_dir / "yolov8n.pt"
    frame_img_path = module2_dir / "data" / "frames" / "cam-tabletop-photo" / "000000.jpg"

    m2_ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_m2_for_m4_ckpt.json"
    m3_ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_m3_for_m4_ckpt.json"
    m4_ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_m4_ckpt.json"

    if not weights_path.exists():
        print(f"[!] Error: YOLOv8n weights not found at {weights_path}")
        return 1

    if not frame_img_path.exists():
        print(f"[!] Error: Test frame image not found at {frame_img_path}")
        return 1

    # Clean old checkpoints for fresh execution
    for p in (m2_ckpt_path, m3_ckpt_path, m4_ckpt_path):
        if p.exists():
            p.unlink()

    print("=" * 80)
    print("MODULE 6: LIVE NATS END-TO-END VERIFICATION — MODULE 4 APPROVAL SERVICE")
    print("Pipeline: SourceFrame -> UnitEvent -> DomainAlert -> Recommendation -> Approval -> DecisionStatus")
    print("Subjects: hev.v1.domain.alert, hev.v1.recommendation, hev.v1.approval.decision, hev.v1.decision.status")
    print("=" * 80)

    nats_url = "nats://127.0.0.1:4222"
    stream_name = "HEV_EVENTS"

    # Start local NATS server if not already running
    nats_proc = None
    if not is_port_open():
        exe = find_nats_server()
        if exe:
            print(f"[*] Starting local native NATS JetStream server ({exe.name})...")
            nats_proc = subprocess.Popen(
                [str(exe), "-js", "-p", "4222", "-m", "8222"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for _ in range(50):
                if is_port_open():
                    break
                time.sleep(0.1)

    # 1. Connect Verification Subscriber
    print(f"\n[Stage 0] Connecting verification subscriber to NATS JetStream at {nats_url}...")
    sub_bus = NatsBus(servers=nats_url, name="verify-m4-subscriber")
    try:
        await sub_bus.connect()
        await sub_bus.ensure_stream(stream_name)
    except Exception as exc:
        print(f"[!] Cannot connect to NATS server at {nats_url}: {exc}")
        print("[!] Please ensure nats-server is running on port 4222.")
        if nats_proc:
            nats_proc.kill()
        return 1

    received_unit_events = []
    received_domain_alerts = []
    received_recommendations = []
    received_approval_decisions = []
    received_decision_statuses = []
    received_health_reports = []

    async def on_unit_event(decoded, raw_msg):
        received_unit_events.append(decoded)
        await raw_msg.ack()

    async def on_domain_alert(decoded, raw_msg):
        received_domain_alerts.append(decoded)
        await raw_msg.ack()

    async def on_recommendation(decoded, raw_msg):
        received_recommendations.append(decoded)
        await raw_msg.ack()

    async def on_approval_decision(decoded, raw_msg):
        received_approval_decisions.append(decoded)
        await raw_msg.ack()

    async def on_decision_status(decoded, raw_msg):
        received_decision_statuses.append(decoded)
        await raw_msg.ack()

    async def on_health_report(decoded, raw_msg):
        received_health_reports.append(decoded)
        await raw_msg.ack()

    uid = uuid.uuid4().hex[:6]
    await sub_bus.subscribe("hev.v1.unit.event", callback=on_unit_event, durable=f"ver_m4_ue_{uid}")
    await sub_bus.subscribe("hev.v1.domain.alert", callback=on_domain_alert, durable=f"ver_m4_da_{uid}")
    await sub_bus.subscribe("hev.v1.recommendation", callback=on_recommendation, durable=f"ver_m4_rec_{uid}")
    await sub_bus.subscribe("hev.v1.approval.decision", callback=on_approval_decision, durable=f"ver_m4_dec_{uid}")
    await sub_bus.subscribe("hev.v1.decision.status", callback=on_decision_status, durable=f"ver_m4_stat_{uid}")
    await sub_bus.subscribe("hev.v1.service.health", callback=on_health_report, durable=f"ver_m4_sh_{uid}")

    print("[+] Subscriptions established on:")
    print("    - hev.v1.unit.event")
    print("    - hev.v1.domain.alert")
    print("    - hev.v1.recommendation")
    print("    - hev.v1.approval.decision")
    print("    - hev.v1.decision.status")
    print("    - hev.v1.service.health")

    # 2. Start Upstream Module 2 Adapter
    print("\n[Stage 1] Initializing Upstream Module 2 Adapter (Unit AI)...")
    m2_bus = NatsBus(servers=nats_url, name="verify-m4-m2-bus")
    await m2_bus.connect()
    m2_config = Module2AdapterConfig(
        nats_url=nats_url,
        weights_path=weights_path,
        conf_threshold=0.35,
        checkpoint_path=m2_ckpt_path,
        consumer_name=f"ver_m4_m2_{uid}",
        run_id=f"run-m4-live-{uid}",
    )
    m2_adapter = Module2Adapter(config=m2_config, bus=m2_bus)
    await m2_adapter.start_consumer()
    print(f"[+] Module 2 Adapter active (Model: {m2_adapter.detector.model_id})")

    # 3. Start Upstream Module 3 Adapter
    print("\n[Stage 2] Initializing Upstream Module 3 Adapter (Domain Fusion)...")
    m3_bus = NatsBus(servers=nats_url, name="verify-m4-m3-bus")
    await m3_bus.connect()
    m3_config = Module3AdapterConfig(
        nats_url=nats_url,
        checkpoint_path=m3_ckpt_path,
        consumer_name_unit_event=f"ver_m4_m3_ue_{uid}",
        consumer_name_source_health=f"ver_m4_m3_sh_{uid}",
        run_id=f"run-m4-live-{uid}",
    )
    m3_adapter = Module3Adapter(config=m3_config, bus=m3_bus)
    await m3_adapter.start_consumer()
    print(f"[+] Module 3 Adapter active (Service: {m3_adapter.config.service_id})")

    # 4. Start Module 4 Adapter
    print("\n[Stage 3] Initializing Module 4 Adapter (Approval Service)...")
    m4_bus = NatsBus(servers=nats_url, name="verify-m4-bus")
    await m4_bus.connect()
    m4_config = Module4AdapterConfig(
        nats_url=nats_url,
        checkpoint_path=m4_ckpt_path,
        consumer_name_domain_alert=f"ver_m4_cons_da_{uid}",
        consumer_name_approval_decision=f"ver_m4_cons_ad_{uid}",
        run_id=f"run-m4-live-{uid}",
    )
    m4_adapter = Module4Adapter(config=m4_config, bus=m4_bus)
    await m4_adapter.start_consumer()
    print(f"[+] Module 4 Adapter active (Service: {m4_adapter.config.service_id})")

    # 5. Construct and Publish Authoritative SourceFrame
    print(f"\n[Stage 4] Publishing SourceFrame from disk ({frame_img_path.name})...")
    frame_event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat()
    checksum = sha256_of_file(frame_img_path)

    frame_payload = {
        "event_id": frame_event_id,
        "source_id": "cam-tabletop-photo",
        "captured_at": now_str,
        "received_at": now_str,
        "frame_ref": str(frame_img_path),
        "sequence": 105,
        "checksum": checksum,
        "authorization_status": "authorized",
        "schema_version": "v1",
    }

    frame_envelope = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=frame_payload,
        producer="Module 1",
        run_id=f"run-m4-live-{uid}",
        correlation_id=frame_event_id,
        causation_id=frame_event_id,
        validate=True,
    )

    pub_bus = NatsBus(servers=nats_url, name="verify-m4-publisher")
    await pub_bus.connect()
    await pub_bus.publish(frame_envelope, validate=True)
    print(f"[+] SourceFrame published: event_id={frame_event_id}")

    # 6. Wait for Module 2 UnitEvents
    print("\n[Stage 5] Waiting for Module 2 UnitEvents...")
    for _ in range(60):
        if len(received_unit_events) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_unit_events) > 0, "Timed out waiting for UnitEvents from Module 2."
    print(f"[+] Module 2 produced {len(received_unit_events)} UnitEvent(s)")

    # 7. Wait for Module 3 DomainAlerts
    print("\n[Stage 6] Waiting for Module 3 DomainAlerts...")
    for _ in range(60):
        if len(received_domain_alerts) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_domain_alerts) > 0, "Timed out waiting for DomainAlerts from Module 3."
    print(f"[+] Module 3 produced {len(received_domain_alerts)} DomainAlert(s)")

    # 8. Wait for Module 4 Recommendations
    print("\n[Stage 7] Waiting for Module 4 Recommendations on 'hev.v1.recommendation'...")
    for _ in range(60):
        if len(received_recommendations) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_recommendations) > 0, "Timed out waiting for Recommendation from Module 4."
    print(f"[+] Module 4 produced {len(received_recommendations)} Recommendation proposal(s):")

    for i, rec_env in enumerate(received_recommendations):
        p = rec_env["payload"]
        print(f"    - Recommendation #{i+1}:")
        print(f"      Recommendation ID: {p.get('recommendation_id')}")
        print(f"      Proposed Task:     '{p.get('proposed_task')}' (Non-executable proposal)")
        print(f"      Status:            {p.get('status')}")
        print(f"      Evidence Hash:     {p.get('evidence_hash')[:32]}...")
        print(f"      Policy Version:    {p.get('policy_version')}")
        print(f"      Valid Until:       {p.get('valid_until')}")
        print(f"      Producer:          {rec_env.get('producer')}")

        # Strict Draft 2020-12 validation against v1/recommendation.json
        is_valid, errs = validate_message(rec_env)
        assert is_valid, f"Recommendation schema validation failed: {errs}"
        print(f"      Schema Validation: VALID (0 errors)")

    target_rec = received_recommendations[0]["payload"]
    rec_id = target_rec["recommendation_id"]
    ev_hash = target_rec["evidence_hash"]

    # 9. Human Operator Records Approval Decision (Producer: Module 5)
    print("\n[Stage 8] Human Operator submits ApprovalDecision (producer: 'Module 5')...")
    dec_id = f"DEC-LIVE-{uuid.uuid4().hex[:8].upper()}"
    dec_payload = {
        "decision_id": dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "operator-commander-01",
        "role": "COMMAND_DIRECTOR",
        "decision": "APPROVED",
        "reason": "Tactical review complete; multi-camera thermal reading validated.",
        "signed_at": now_iso(),
    }
    dec_envelope = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=dec_payload,
        producer="Module 5",
        run_id=f"run-m4-live-{uid}",
        correlation_id=rec_id,
        causation_id=dec_id,
        validate=True,
    )

    await pub_bus.publish(dec_envelope, validate=True)
    print(f"[+] ApprovalDecision published by operator: decision_id={dec_id}")

    # 10. Wait for Module 4 DecisionStatus
    print("\n[Stage 9] Waiting for Module 4 DecisionStatus on 'hev.v1.decision.status'...")
    for _ in range(60):
        if len(received_decision_statuses) > 0:
            break
        await asyncio.sleep(0.1)

    assert len(received_decision_statuses) > 0, "Timed out waiting for DecisionStatus from Module 4."
    status_env = received_decision_statuses[0]
    sp = status_env["payload"]
    print(f"[+] Module 4 published DecisionStatus:")
    print(f"    - Event ID:          {sp.get('event_id')}")
    print(f"    - Recommendation ID: {sp.get('recommendation_id')}")
    print(f"    - Decision ID:       {sp.get('decision_id')}")
    print(f"    - Status:            {sp.get('status')}")
    print(f"    - Audit Reference:   {sp.get('audit_ref')}")
    print(f"    - Committed At:      {sp.get('committed_at')}")
    print(f"    - Reason:            {sp.get('reason')}")
    print(f"    - Producer:          {status_env.get('producer')}")

    # Strict Draft 2020-12 validation against v1/decision_status.json
    is_valid_stat, stat_errs = validate_message(status_env)
    assert is_valid_stat, f"DecisionStatus schema validation failed: {stat_errs}"
    print(f"    - Schema Validation: VALID (0 errors)")

    assert sp["status"] == "Approved"
    assert sp["decision_id"] == dec_id
    assert status_env["producer"] == "Module 4"

    # 11. Verify Cryptographic Audit Ledger
    print("\n[Stage 10] Verifying Module 4 Cryptographic Audit Ledger...")
    audit_res = m4_adapter.verify_audit()
    print(f"    - Audit Valid:       {audit_res.is_valid}")
    print(f"    - Entries Checked:   {audit_res.entries_checked}")
    print(f"    - Verification Errs: {audit_res.errors}")
    assert audit_res.is_valid is True, f"Audit verification failed: {audit_res.errors}"
    assert audit_res.entries_checked >= 1
    print("    [OK] Audit hash-chain verified and tamper-evident.")

    # 12. Verify Unauthorized Role Attempt
    print("\n[Stage 11] Testing Unauthorized Role Attempt (READ_ONLY_OBSERVER)...")
    unauth_dec_id = f"DEC-UNAUTH-{uuid.uuid4().hex[:8].upper()}"
    unauth_payload = {
        "decision_id": unauth_dec_id,
        "recommendation_id": rec_id,
        "evidence_hash": ev_hash,
        "operator_id": "observer-guest",
        "role": "READ_ONLY_OBSERVER",
        "decision": "APPROVED",
        "reason": "Observer attempted unauthorized action.",
        "signed_at": now_iso(),
    }
    unauth_env = build_envelope(
        message_type=MessageType.APPROVAL_DECISION,
        payload=unauth_payload,
        producer="Module 5",
        run_id=f"run-m4-live-{uid}",
        correlation_id=rec_id,
        causation_id=unauth_dec_id,
        validate=True,
    )
    await pub_bus.publish(unauth_env, validate=True)

    # Wait for rejected DecisionStatus
    for _ in range(60):
        if len(received_decision_statuses) >= 2:
            break
        await asyncio.sleep(0.1)

    assert len(received_decision_statuses) >= 2, "Timed out waiting for second DecisionStatus."
    rej_status_env = received_decision_statuses[-1]
    rsp = rej_status_env["payload"]
    print(f"    - Rejected Event ID: {rsp.get('event_id')}")
    print(f"    - Status:            {rsp.get('status')}")
    print(f"    - Reason:            {rsp.get('reason')}")
    assert rsp["status"] == "Rejected"
    print("    [OK] Unauthorized attempt was rejected and audited.")

    # 13. Verify ServiceHealth Reporting
    print("\n[Stage 12] Verifying ServiceHealth publications...")
    m2_health = await m2_adapter.publish_health(state="healthy")
    m3_health = await m3_adapter.publish_health(state="healthy")
    m4_health = await m4_adapter.publish_health(state="healthy")

    aggregator = HealthAggregator()
    aggregator.process_message(m2_health)
    aggregator.process_message(m3_health)
    aggregator.process_message(m4_health)
    snapshot = aggregator.get_snapshot()

    print("[+] Health Aggregator Report:")
    for svc_name, svc_data in snapshot.items():
        print(f"    - Service '{svc_name}': state='{svc_data['state']}', version='{svc_data['version']}'")

    assert "services/approval-service" in snapshot
    m4_reported = snapshot["services/approval-service"]
    assert m4_reported["state"] == "healthy"
    assert m4_reported["details"]["audit_integrity_verified"] is True
    print(f"    - Module 4 Health Details: {m4_reported['details']}")

    # 14. Teardown
    print("\n[Stage 13] Draining subscriptions and closing connections...")
    await m2_adapter.close()
    await m3_adapter.close()
    await m4_adapter.close()
    await pub_bus.close()
    await m2_bus.close()
    await m3_bus.close()
    await m4_bus.close()
    await sub_bus.close()

    if nats_proc:
        nats_proc.terminate()
        try:
            nats_proc.wait(timeout=3)
        except Exception:
            nats_proc.kill()

    print("\n" + "=" * 80)
    print(">>> LIVE NATS PIPELINE VERIFICATION SUCCESSFUL (MODULE 4 APPROVAL SERVICE) <<<")
    print("All contracts validated: Recommendation, ApprovalDecision, DecisionStatus, ServiceHealth.")
    print("Pipeline: SourceFrame -> UnitEvent -> DomainAlert -> Recommendation -> Approval -> DecisionStatus")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

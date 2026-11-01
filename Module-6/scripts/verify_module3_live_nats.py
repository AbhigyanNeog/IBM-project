#!/usr/bin/env python3
"""End-to-End Live NATS Verification for Module 3 Integration Pipeline.

Performs complete multi-stage integration verification:
Stage 1: Valid SourceFrame is published to NATS JetStream ('hev.v1.source.frame').
Stage 2: Module 2 Adapter receives frame, executes real YOLOv8n UnitDetector,
         IOUTracker, and publishes UnitEvents to 'hev.v1.unit.event'.
Stage 3: Module 3 Adapter receives UnitEvent, executes real Domain Fusion pipeline
         (EntityMatcher, FusionEngine, RiskScorer, ExplainabilityGenerator, ExpiryManager).
Stage 4: Module 3 Adapter publishes contract-validated DomainAlert to 'hev.v1.domain.alert'.
Stage 5: Verification subscriber receives DomainAlert and validates strictly against
         frozen JSON schemas (Draft 2020-12).
Stage 6: Both Module 2 and Module 3 publish ServiceHealth heartbeats to 'hev.v1.service.health'
         and are verified by Module 6 HealthAggregator.
"""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import uuid

# Ensure Module-6/src is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6.adapters.module2_adapter import Module2Adapter, Module2AdapterConfig, sha256_of_file
from module6.adapters.module3_adapter import Module3Adapter, Module3AdapterConfig
from module6.builder import build_envelope
from module6.health_aggregator import HealthAggregator
from module6.nats_bus import NatsBus
from module6.registry import MessageType
from module6.validator import validate_message


import shutil
import socket
import subprocess
import time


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
    m2_ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_m2_for_m3_ckpt.json"
    m3_ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_m3_ckpt.json"

    if not weights_path.exists():
        print(f"[!] Error: YOLOv8n weights not found at {weights_path}")
        return 1

    if not frame_img_path.exists():
        print(f"[!] Error: Test frame image not found at {frame_img_path}")
        return 1

    # Clean old checkpoints for fresh execution
    for p in (m2_ckpt_path, m3_ckpt_path):
        if p.exists():
            p.unlink()

    print("=" * 70)
    print("MODULE 6: LIVE NATS END-TO-END PIPELINE VERIFICATION")
    print("SourceFrame -> Module 2 Unit AI -> UnitEvent -> Module 3 Domain Fusion -> DomainAlert")
    print("=" * 70)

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
    print(f"\n[Stage 0] Connecting subscriber to NATS JetStream at {nats_url}...")
    sub_bus = NatsBus(servers=nats_url, name="verify-subscriber")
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
    received_health_reports = []

    async def on_unit_event(decoded, raw_msg):
        received_unit_events.append(decoded)
        await raw_msg.ack()

    async def on_domain_alert(decoded, raw_msg):
        received_domain_alerts.append(decoded)
        await raw_msg.ack()

    async def on_health_report(decoded, raw_msg):
        received_health_reports.append(decoded)
        await raw_msg.ack()

    uid = uuid.uuid4().hex[:6]
    await sub_bus.subscribe("hev.v1.unit.event", callback=on_unit_event, durable=f"ver_ue_{uid}")
    await sub_bus.subscribe("hev.v1.domain.alert", callback=on_domain_alert, durable=f"ver_da_{uid}")
    await sub_bus.subscribe("hev.v1.service.health", callback=on_health_report, durable=f"ver_sh_{uid}")
    print("[+] Subscriptions established on:")
    print("    - hev.v1.unit.event")
    print("    - hev.v1.domain.alert")
    print("    - hev.v1.service.health")

    # 2. Start Module 2 Adapter
    print("\n[Stage 1] Initializing Module 2 Adapter (Unit AI)...")
    m2_bus = NatsBus(servers=nats_url, name="verify-m2-bus")
    await m2_bus.connect()
    m2_config = Module2AdapterConfig(
        nats_url=nats_url,
        weights_path=weights_path,
        conf_threshold=0.35,
        checkpoint_path=m2_ckpt_path,
        consumer_name=f"ver_m2_cons_{uid}",
        run_id=f"run-e2e-live-{uid}",
    )
    m2_adapter = Module2Adapter(config=m2_config, bus=m2_bus)
    await m2_adapter.start_consumer()
    print(f"[+] Module 2 Adapter active (Model: {m2_adapter.detector.model_id}, weights verified)")

    # 3. Start Module 3 Adapter
    print("\n[Stage 2] Initializing Module 3 Adapter (Domain Fusion)...")
    m3_bus = NatsBus(servers=nats_url, name="verify-m3-bus")
    await m3_bus.connect()
    m3_config = Module3AdapterConfig(
        nats_url=nats_url,
        checkpoint_path=m3_ckpt_path,
        consumer_name_unit_event=f"ver_m3_cons_ue_{uid}",
        consumer_name_source_health=f"ver_m3_cons_sh_{uid}",
        run_id=f"run-e2e-live-{uid}",
    )
    m3_adapter = Module3Adapter(config=m3_config, bus=m3_bus)
    await m3_adapter.start_consumer()
    print(f"[+] Module 3 Adapter active (Service: {m3_adapter.config.service_id})")

    # 4. Construct and Publish Authoritative SourceFrame
    print(f"\n[Stage 3] Publishing SourceFrame from disk ({frame_img_path.name})...")
    frame_event_id = str(uuid.uuid4())
    now_str = datetime.now(timezone.utc).isoformat()
    checksum = sha256_of_file(frame_img_path)

    frame_payload = {
        "event_id": frame_event_id,
        "source_id": "cam-tabletop-photo",
        "captured_at": now_str,
        "received_at": now_str,
        "frame_ref": str(frame_img_path),
        "sequence": 100,
        "checksum": checksum,
        "authorization_status": "authorized",
        "schema_version": "v1",
    }

    frame_envelope = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=frame_payload,
        producer="Module 1",
        run_id=f"run-e2e-live-{uid}",
        correlation_id=frame_event_id,
        causation_id=frame_event_id,
        validate=True,
    )

    pub_bus = NatsBus(servers=nats_url, name="verify-publisher")
    await pub_bus.connect()
    await pub_bus.publish(frame_envelope, validate=True)
    print(f"[+] SourceFrame published: event_id={frame_event_id}")

    # 5. Wait for Module 2 UnitEvents
    print("\n[Stage 4] Waiting for Module 2 UnitEvents...")
    for _ in range(60):
        if len(received_unit_events) > 0:
            break
        await asyncio.sleep(0.1)

    if not received_unit_events:
        print("[!] Timed out waiting for UnitEvents from Module 2.")
        return 1

    print(f"[+] Module 2 produced {len(received_unit_events)} UnitEvent(s):")
    for i, ue in enumerate(received_unit_events):
        p = ue["payload"]
        print(f"    - Detection #{i+1}: class='{p.get('class')}', conf={p.get('confidence')}, track='{p.get('track_id')}'")
        is_valid, errs = validate_message(ue)
        assert is_valid, f"UnitEvent schema validation failed: {errs}"

    # 6. Wait for Module 3 DomainAlerts
    print("\n[Stage 5] Waiting for Module 3 DomainAlerts (Domain Fusion & Risk Scoring)...")
    for _ in range(60):
        if len(received_domain_alerts) > 0:
            break
        await asyncio.sleep(0.1)

    if not received_domain_alerts:
        print("[!] Timed out waiting for DomainAlerts from Module 3.")
        return 1

    print(f"[+] Module 3 produced {len(received_domain_alerts)} DomainAlert(s):")
    for i, da in enumerate(received_domain_alerts):
        p = da["payload"]
        print(f"    - Alert #{i+1}: alert_id='{p.get('alert_id')}'")
        print(f"      Risk Level: {p.get('risk_level')}, Risk Score: {p.get('risk_score')}, Confidence: {p.get('confidence')}")
        print(f"      Zone: {p.get('zone')}, Class: {p.get('primary_class')}")
        print(f"      Supporting Events: {p.get('supporting_event_ids')}")
        print(f"      Participating Sources: {p.get('participating_sources')}")
        print(f"      Evidence Hash: {p.get('evidence_hash')}")
        print(f"      Explanation: {p.get('explanation')[:120]}...")
        print(f"      Valid Until: {p.get('valid_until')}")

        # Strict validation against frozen schema
        is_valid, errs = validate_message(da)
        assert is_valid, f"DomainAlert failed schema validation: {errs}"
        print(f"      Schema Validation: VALID (0 errors)")

    # 7. Verify Health Reporting
    print("\n[Stage 6] Verifying ServiceHealth publications...")
    m2_health = await m2_adapter.publish_health(state="healthy")
    m3_health = await m3_adapter.publish_health(state="healthy")

    # Ingest into HealthAggregator
    aggregator = HealthAggregator()
    aggregator.process_message(m2_health)
    aggregator.process_message(m3_health)
    snapshot = aggregator.get_snapshot()

    print("[+] Health Aggregator Report:")
    for svc_name, svc_data in snapshot.items():
        print(f"    - Service '{svc_name}': state='{svc_data['state']}', version='{svc_data['version']}'")

    assert "module2-unit-ai" in snapshot
    assert "services/domain-fusion" in snapshot
    assert snapshot["services/domain-fusion"]["state"] == "healthy"

    # 8. Teardown
    print("\n[Stage 7] Draining subscriptions and closing connections...")
    await m2_adapter.close()
    await m3_adapter.close()
    await pub_bus.close()
    await m2_bus.close()
    await m3_bus.close()
    await sub_bus.close()

    if nats_proc:
        nats_proc.terminate()
        try:
            nats_proc.wait(timeout=3)
        except Exception:
            nats_proc.kill()

    print("\n" + "=" * 70)
    print(">>> LIVE NATS PIPELINE VERIFICATION SUCCESSFUL <<<")
    print("All contracts validated, AI executed, fusion scored, alerts published.")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

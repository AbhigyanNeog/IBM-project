#!/usr/bin/env python3
"""End-to-End Live NATS Verification for Module 2 Integration Adapter.

Validates that:
1. Module 2 Integration Adapter connects to live NATS JetStream infrastructure.
2. An authoritative SourceFrame envelope published to 'hev.v1.source.frame' is received.
3. Real Module 2 AI processing pipeline (YOLOv8n UnitDetector, IOUTracker, LocalRuleEngine)
   executes on the frame image.
4. Valid UnitEvent envelopes are published to JetStream subject 'hev.v1.unit.event'.
5. Downstream subscriber receives the UnitEvent messages.
6. Received envelopes strictly validate against the frozen v1 CommonMessageEnvelope
   and UnitEvent JSON Schemas.
7. ServiceHealth telemetry is published to 'hev.v1.service.health' and conforms
   to the frozen ServiceHealth schema.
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
from module6.builder import build_envelope
from module6.nats_bus import NatsBus
from module6.registry import MessageType
from module6.validator import validate_message


async def main() -> int:
    workspace_root = REPO_ROOT.parent
    module2_dir = workspace_root / "Module 2"
    weights_path = module2_dir / "yolov8n.pt"
    frame_img_path = module2_dir / "data" / "frames" / "cam-tabletop-photo" / "000000.jpg"
    ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_m2_checkpoint.json"

    if not weights_path.exists():
        print(f"[!] Error: YOLOv8n model weights not found at {weights_path}")
        return 1

    if not frame_img_path.exists():
        print(f"[!] Error: Test frame image not found at {frame_img_path}")
        return 1

    # Remove previous test checkpoint to ensure fresh processing
    if ckpt_path.exists():
        ckpt_path.unlink()

    print("=" * 65)
    print("MODULE 6: LIVE NATS END-TO-END VERIFICATION (MODULE 2 ADAPTER)")
    print("=" * 65)

    # 1. Connect subscriber client to NATS JetStream
    nats_url = "nats://127.0.0.1:4222"
    print(f"[1] Connecting subscriber client to NATS JetStream ({nats_url})...")
    sub_bus = NatsBus(servers=nats_url, name="verify-subscriber")
    await sub_bus.connect()
    await sub_bus.ensure_stream("HEV_EVENTS")

    received_unit_events = []
    received_health_events = []

    async def on_unit_event(decoded, raw_msg):
        received_unit_events.append(decoded)
        await raw_msg.ack()

    async def on_health_event(decoded, raw_msg):
        received_health_events.append(decoded)
        await raw_msg.ack()

    durable_ue_sub = f"verify_m2_ue_sub_{uuid.uuid4().hex[:6]}"
    durable_h_sub = f"verify_m2_h_sub_{uuid.uuid4().hex[:6]}"

    await sub_bus.subscribe(
        "hev.v1.unit.event", callback=on_unit_event, durable=durable_ue_sub
    )
    await sub_bus.subscribe(
        "hev.v1.service.health", callback=on_health_event, durable=durable_h_sub
    )
    print("[+] Subscriptions established on 'hev.v1.unit.event' and 'hev.v1.service.health'.")

    # 2. Initialize Module 2 Adapter
    print("[2] Initializing Module 2 Adapter with real YOLOv8n detector...")
    adapter_bus = NatsBus(servers=nats_url, name="verify-m2-adapter")
    await adapter_bus.connect()

    config = Module2AdapterConfig(
        nats_url=nats_url,
        weights_path=weights_path,
        conf_threshold=0.35,
        checkpoint_path=ckpt_path,
        consumer_name=f"verify_m2_consumer_{uuid.uuid4().hex[:6]}",
        run_id="run-verify-m2-live",
    )
    adapter = Module2Adapter(config=config, bus=adapter_bus)
    await adapter.start_consumer()
    print(f"[+] Adapter push consumer active (Model ID: {adapter.detector.model_id}, Hash: {adapter.detector.model_hash[:20]}...)")

    # 3. Build and Publish a valid SourceFrame message (matching Module 1 output)
    print("[3] Publishing real SourceFrame to 'hev.v1.source.frame'...")
    frame_event_id = str(uuid.uuid4())
    frame_checksum = sha256_of_file(frame_img_path)
    now_str = datetime.now(timezone.utc).isoformat()

    source_frame_payload = {
        "event_id": frame_event_id,
        "source_id": "cam-tabletop-photo",
        "captured_at": now_str,
        "received_at": now_str,
        "frame_ref": str(frame_img_path),
        "sequence": 0,
        "checksum": frame_checksum,
        "authorization_status": "authorized",
        "schema_version": "v1",
    }

    source_frame_envelope = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=source_frame_payload,
        producer="Module 1",
        run_id="run-verify-m2-live",
        correlation_id=frame_event_id,
        causation_id=frame_event_id,
        validate=True,
    )

    pub_bus = NatsBus(servers=nats_url, name="verify-m1-mock-publisher")
    await pub_bus.connect()
    await pub_bus.publish(source_frame_envelope, validate=True)
    print(f"[+] Published SourceFrame: {frame_event_id} (ref: {frame_img_path.name})")

    # 4. Wait for Module 2 Adapter to process frame and publish UnitEvents
    print("[4] Waiting for AI inference and JetStream publication to 'hev.v1.unit.event'...")
    for _ in range(60):
        if len(received_unit_events) > 0:
            break
        await asyncio.sleep(0.1)

    print(f"    Delivered to hev.v1.unit.event: {len(received_unit_events)} messages")
    if not received_unit_events:
        print("[!] Error: No UnitEvent messages delivered to subscriber within timeout.")
        await adapter.close()
        await sub_bus.close()
        await pub_bus.close()
        return 1

    # 5. Validate all received UnitEvent envelopes against authoritative JSON Schema
    print("[5] Validating all received UnitEvent envelopes against frozen JSON Schemas...")
    for idx, msg in enumerate(received_unit_events):
        validate_message(msg, raise_on_error=True)
        payload = msg.get("payload", {})
        assert payload.get("parent_frame_id") == frame_event_id, "parent_frame_id must match SourceFrame event_id"
        assert msg.get("producer") == "Module 2", "producer must be 'Module 2'"
        assert msg.get("message_type") == "UnitEvent", "message_type must be 'UnitEvent'"

    print(f"[+] All {len(received_unit_events)} received UnitEvent envelopes PASSED strict schema validation (0 errors)!")

    # 6. Test ServiceHealth publication
    print("[6] Testing ServiceHealth publication and schema validation...")
    health_env = await adapter.publish_health(state="healthy")
    for _ in range(30):
        if len(received_health_events) > 0:
            break
        await asyncio.sleep(0.1)

    print(f"    Delivered to hev.v1.service.health: {len(received_health_events)} messages")
    assert len(received_health_events) > 0, "ServiceHealth must be received by subscriber"
    validate_message(received_health_events[-1], raise_on_error=True)
    print("[+] Received ServiceHealth envelope PASSED schema validation!")

    # 7. Print Sample Delivered Messages
    sample_ue = received_unit_events[0]
    sample_payload = sample_ue.get("payload", {})
    print("-" * 65)
    print("SAMPLE DELIVERED UNIT EVENT:")
    print(f"  Envelope Message ID : {sample_ue.get('message_id')}")
    print(f"  Producer            : {sample_ue.get('producer')}")
    print(f"  Parent Frame ID     : {sample_payload.get('parent_frame_id')}")
    print(f"  Detected Class      : {sample_payload.get('class')}")
    print(f"  Track ID            : {sample_payload.get('track_id')}")
    print(f"  Confidence          : {sample_payload.get('confidence')}")
    print(f"  Region              : {sample_payload.get('region')}")
    print(f"  Model ID            : {sample_payload.get('model_id')}")
    print(f"  Model Hash          : {sample_payload.get('model_hash')[:24]}...")
    print("-" * 65)
    sample_health = received_health_events[-1]
    sample_h_payload = sample_health.get("payload", {})
    print("SAMPLE DELIVERED SERVICE HEALTH:")
    print(f"  Service ID          : {sample_h_payload.get('service_id')}")
    print(f"  State               : {sample_h_payload.get('state')}")
    print(f"  Model ID            : {sample_h_payload.get('details', {}).get('model_id')}")
    print(f"  Processed Frames    : {sample_h_payload.get('details', {}).get('telemetry', {}).get('processed_frames')}")
    print(f"  Published Events    : {sample_h_payload.get('details', {}).get('telemetry', {}).get('published_unit_events')}")
    print(f"  Latency p50 / p95   : {sample_h_payload.get('details', {}).get('telemetry', {}).get('latency_p50_ms')}ms / {sample_h_payload.get('details', {}).get('telemetry', {}).get('latency_p95_ms')}ms")
    print("-" * 65)

    # 8. Clean teardown
    await adapter.close()
    await sub_bus.close()
    await pub_bus.close()
    print("[+] LIVE NATS INTEGRATION VERIFIED WITH 100% SUCCESS.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

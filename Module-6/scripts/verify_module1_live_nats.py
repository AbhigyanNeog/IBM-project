#!/usr/bin/env python3
"""End-to-End Live NATS Verification for Module 1 Integration Adapter.

Validates that:
1. Real Module 1 SourceFrame and SourceHealth records are read from disk.
2. The records are wrapped into frozen v1 CommonMessageEnvelopes.
3. Envelopes are published to NATS JetStream subjects 'hev.v1.source.frame' and 'hev.v1.source.health'.
4. Subscribers receive the messages from the JetStream stream 'HEV_EVENTS'.
5. Received messages are validated against the authoritative frozen JSON Schemas.
"""

import asyncio
import json
from pathlib import Path
import sys

# Add Module-6/src to python path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6.adapters.module1_adapter import Module1Adapter, Module1AdapterConfig
from module6.nats_bus import NatsBus
from module6.validator import validate_message


async def main() -> int:
    workspace_root = REPO_ROOT.parent
    events_path = workspace_root / "Module 1" / "data" / "events.jsonl"
    health_path = workspace_root / "Module 1" / "data" / "source_health.jsonl"
    ckpt_path = REPO_ROOT / "data" / "checkpoints" / "live_verify_checkpoint.json"

    if not events_path.exists() or not health_path.exists():
        print(f"[!] Error: Module 1 data files not found at {events_path}")
        return 1

    # Remove temporary test checkpoint
    if ckpt_path.exists():
        ckpt_path.unlink()

    print("=" * 65)
    print("MODULE 6: LIVE NATS END-TO-END VERIFICATION (MODULE 1 ADAPTER)")
    print("=" * 65)

    print("[1] Connecting subscriber client to NATS JetStream (127.0.0.1:4222)...")
    sub_bus = NatsBus(servers="nats://127.0.0.1:4222", name="verify-subscriber")
    await sub_bus.connect()
    await sub_bus.ensure_stream("HEV_EVENTS")

    received_frames = []
    received_health = []

    async def on_frame(decoded, raw_msg):
        received_frames.append(decoded)
        await raw_msg.ack()

    async def on_health(decoded, raw_msg):
        received_health.append(decoded)
        await raw_msg.ack()

    await sub_bus.subscribe(
        "hev.v1.source.frame", callback=on_frame, durable="verify_m1_frame_sub"
    )
    await sub_bus.subscribe(
        "hev.v1.source.health", callback=on_health, durable="verify_m1_health_sub"
    )
    print("[+] Subscriptions established on 'hev.v1.source.frame' and 'hev.v1.source.health'.")

    print("[2] Initializing Module 1 Adapter with real Module 1 JSONL streams...")
    pub_bus = NatsBus(servers="nats://127.0.0.1:4222", name="adapter-publisher")
    await pub_bus.connect()

    config = Module1AdapterConfig(
        events_path=events_path,
        health_path=health_path,
        checkpoint_path=ckpt_path,
        nats_url="nats://127.0.0.1:4222",
        batch_size=5,
    )
    adapter = Module1Adapter(config=config, bus=pub_bus)

    print("[3] Executing adapter sync_once (publishing batch of 5 records per stream)...")
    summary = await adapter.sync_once(max_records_per_file=5)
    print(f"    Records Read      : {summary.total_read}")
    print(f"    Published to NATS : {summary.total_published}")
    print(f"    Validation Errors : {summary.total_validation_errors}")
    print(f"    Publish Errors    : {summary.total_publish_errors}")

    if summary.total_publish_errors > 0:
        print("[!] Publish errors occurred during sync.")
        await sub_bus.close()
        await pub_bus.close()
        return 1

    print("[4] Waiting for NATS JetStream delivery to subscribers...")
    for _ in range(40):
        if len(received_frames) >= 5 and len(received_health) >= 5:
            break
        await asyncio.sleep(0.1)

    print(f"    Delivered to hev.v1.source.frame : {len(received_frames)} messages")
    print(f"    Delivered to hev.v1.source.health: {len(received_health)} messages")

    assert len(received_frames) == 5, f"Expected 5 frames, got {len(received_frames)}"
    assert len(received_health) == 5, f"Expected 5 health records, got {len(received_health)}"

    print("[5] Validating all received messages against authoritative JSON Schemas...")
    for i, frame_env in enumerate(received_frames, 1):
        validate_message(frame_env, raise_on_error=True)
        assert frame_env["message_type"] == "SourceFrame"
        assert frame_env["producer"] == "Module 1"
        assert frame_env["schema_version"] == "1.0.0"
        assert "frame_ref" in frame_env["payload"]
        assert "checksum" in frame_env["payload"]
        assert frame_env["correlation_id"] == frame_env["payload"]["event_id"]

    for i, health_env in enumerate(received_health, 1):
        validate_message(health_env, raise_on_error=True)
        assert health_env["message_type"] == "SourceHealth"
        assert health_env["producer"] == "Module 1"
        assert health_env["schema_version"] == "1.0.0"
        assert isinstance(health_env["payload"]["reason"], str)
        assert health_env["payload"]["reason"] == ""  # transformed null -> ""
        assert "state" in health_env["payload"]
        assert health_env["correlation_id"] == health_env["payload"]["event_id"]

    print("[+] ALL 10 DELIVERED MESSAGES PASSED SCHEMA VALIDATION (0 ERRORS)!")
    print("-" * 65)
    print("SAMPLE DELIVERED SOURCE FRAME:")
    print(f"  Envelope Message ID : {received_frames[0]['message_id']}")
    print(f"  Payload Event ID    : {received_frames[0]['payload']['event_id']}")
    print(f"  Frame Ref           : {received_frames[0]['payload']['frame_ref']}")
    print(f"  Sequence            : {received_frames[0]['payload']['sequence']}")
    print(f"  Checksum            : {received_frames[0]['payload']['checksum']}")
    print("-" * 65)
    print("SAMPLE DELIVERED SOURCE HEALTH:")
    print(f"  Envelope Message ID : {received_health[0]['message_id']}")
    print(f"  Payload Event ID    : {received_health[0]['payload']['event_id']}")
    print(f"  State               : {received_health[0]['payload']['state']}")
    print(f"  Frame Rate          : {received_health[0]['payload']['frame_rate']} FPS")
    print(f"  Transformed Reason  : \"{received_health[0]['payload']['reason']}\" (valid string)")
    print("-" * 65)

    # Clean up connections
    await sub_bus.close()
    await pub_bus.close()

    # Clean up test checkpoint
    if ckpt_path.exists():
        ckpt_path.unlink()

    print("[+] LIVE NATS INTEGRATION VERIFIED WITH 100% SUCCESS.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

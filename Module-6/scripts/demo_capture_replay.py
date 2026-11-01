"""Demonstration Script for Module 6 JSONL Capture & Replay.

Demonstrates:
  Mock Publisher -> NATS JetStream -> MessageCapture -> JSONL File
  JSONL File -> Dry-Run Audit (no NATS publish)
  JSONL File -> MessageReplayer -> NATS JetStream -> MockSubscriber
"""

import asyncio
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6 import (
    DEFAULT_STREAM_NAME,
    MessageCapture,
    MessageType,
    MockPublisher,
    MockSubscriber,
    NatsBus,
    replay_jsonl,
)
from module6.replay import run_replay_cli


def is_port_open(host: str = "127.0.0.1", port: int = 4222) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


async def main():
    print("=" * 70)
    print("MODULE 6: JSONL CAPTURE & REPLAY LIVE DEMONSTRATION")
    print("=" * 70)

    # 1. Ensure NATS server is running
    server_proc = None
    if not is_port_open():
        exe = Path(__file__).resolve().parent.parent / ".venv" / "Scripts" / "nats-server.exe"
        if not exe.exists():
            print("[!] Error: nats-server not running and binary not found in .venv.")
            sys.exit(1)
        print("[*] Starting local nats-server...")
        server_proc = subprocess.Popen([str(exe), "-js", "-p", "4222", "-m", "8222"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if is_port_open():
                break
            time.sleep(0.1)

    bus = NatsBus(servers="nats://127.0.0.1:4222")
    try:
        await bus.connect()
        await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="memory")
        print("[1] Connected to NATS JetStream at nats://127.0.0.1:4222")
    except Exception as e:
        print(f"[!] Failed to connect to NATS: {e}")
        if server_proc:
            server_proc.kill()
        sys.exit(1)

    demo_dir = Path(__file__).resolve().parent.parent / "fixtures" / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    capture_path = demo_dir / "demo_captured_stream.jsonl"

    try:
        # 2. Start MessageCapture
        print(f"\n[2] Initializing MessageCapture -> '{capture_path.name}'")
        capture = MessageCapture(bus=bus, output_path=capture_path, overwrite=True, write_manifest=True)
        await capture.start()

        # 3. Publish 5 diverse synthetic messages
        publisher = MockPublisher(bus=bus, run_id="demo-run-99")
        demo_types = [
            MessageType.SOURCE_FRAME,
            MessageType.SOURCE_HEALTH,
            MessageType.UNIT_EVENT,
            MessageType.DOMAIN_ALERT,
            MessageType.RECOMMENDATION,
        ]
        print(f"\n[3] MockPublisher publishing {len(demo_types)} contract-valid messages:")
        published_ids = []
        for i, mt in enumerate(demo_types, start=1):
            msg = publisher.create_message(
                mt,
                seq=i,
                correlation_id=f"demo-corr-{i}",
                causation_id=f"demo-caus-{i}",
            )
            sent_msg, ack = await publisher.publish(msg)
            published_ids.append(sent_msg["message_id"])
            print(f"    - [{mt.value}] ID: {sent_msg['message_id']} (seq: {ack.seq})")

        # Wait for capture to receive all messages
        for _ in range(30):
            if capture.captured_count == len(demo_types):
                break
            await asyncio.sleep(0.05)

        await capture.stop()
        print(f"\n[4] Capture complete! {capture.captured_count} records captured to disk.")
        manifest_path = capture_path.with_suffix(".manifest.json")
        print(f"    Capture File   : {capture_path}")
        print(f"    Manifest File  : {manifest_path}")

        # 4. Perform Dry-Run Audit
        print("\n" + "-" * 70)
        print("[5] Executing DRY-RUN REPLAY INSPECTION (No NATS publish):")
        print("-" * 70)
        dry_code = await run_replay_cli(input_path=str(capture_path), dry_run=True)
        assert dry_code == 0

        # 5. Live Replay to NATS
        print("\n" + "-" * 70)
        print("[6] Setting up MockSubscriber and executing LIVE REPLAY (with 50ms delay):")
        print("-" * 70)
        subscriber = MockSubscriber(bus)
        await subscriber.subscribe_all()

        replay_stats = await replay_jsonl(input_path=capture_path, bus=bus, delay=0.05)
        print(f"    Replay finished: {replay_stats.published_records} records published to NATS.")

        # 6. Await receipt
        received = await subscriber.wait_for_count(len(demo_types), timeout=4.0)
        print(f"    MockSubscriber received: {len(received)} messages.")

        # 7. Verification of fidelity
        print("\n[7] Verifying Message Fidelity:")
        for idx, (orig_id, rec_msg) in enumerate(zip(published_ids, received), start=1):
            assert rec_msg["message_id"] == orig_id, f"ID mismatch at index {idx}!"
            print(f"    [OK] Msg {idx}: Type={rec_msg['message_type']:<15} ID={rec_msg['message_id']} Match Verified")

        await subscriber.close()

    finally:
        await bus.close()
        if server_proc:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=3)
            except Exception:
                server_proc.kill()

    print("\n" + "=" * 70)
    print("DEMONSTRATION COMPLETE: ALL CHECKS PASSED")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())

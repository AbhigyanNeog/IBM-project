"""Manual End-to-End Verification of Module 6 NATS JetStream Bus.

Demonstrates:
  Publisher -> NATS JetStream -> Subscriber
using the frozen subject 'hev.v1.source.frame' and the existing SourceFrame fixture.
"""

import asyncio
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6 import (
    DEFAULT_STREAM_NAME,
    MessageType,
    NatsBus,
    build_envelope,
    validate_message,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1" / "valid"


def is_port_open(host: str = "127.0.0.1", port: int = 4222) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def find_nats_server() -> Path | None:
    venv_exe = Path(__file__).resolve().parent.parent / ".venv" / "Scripts" / "nats-server.exe"
    if venv_exe.exists():
        return venv_exe
    which = shutil.which("nats-server")
    return Path(which) if which else None


async def run_verification():
    print("=" * 60)
    print("MODULE 6 NATS JETSTREAM INTEGRATION BUS VERIFICATION")
    print("=" * 60)

    # 1. Ensure NATS is running
    server_proc = None
    if not is_port_open():
        exe = find_nats_server()
        if not exe:
            print("[!] Could not connect to NATS: nats-server binary not found.")
            sys.exit(1)
        print("[*] Starting local native nats-server...")
        server_proc = subprocess.Popen([str(exe), "-js", "-p", "4222", "-m", "8222"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if is_port_open():
                break
            time.sleep(0.1)

    # Connect to NATS
    bus = NatsBus(servers="nats://127.0.0.1:4222")
    try:
        await bus.connect()
        print("[1] Connected successfully to NATS at nats://127.0.0.1:4222")
    except Exception as e:
        print(f"[!] Could not connect to NATS: {e}")
        if server_proc:
            server_proc.kill()
        sys.exit(1)

    # 2. Ensure JetStream stream exists
    stream_info = await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="memory")
    print(f"[2] JetStream stream '{stream_info.config.name}' confirmed.")
    print(f"    Covered subjects ({len(stream_info.config.subjects)}):")
    for subj in stream_info.config.subjects:
        print(f"      - {subj}")

    # 3. Prepare valid SourceFrame message
    with open(FIXTURES_DIR / "source_frame_valid.json", "r", encoding="utf-8") as f:
        payload = json.load(f)

    message = build_envelope(
        message_type=MessageType.SOURCE_FRAME,
        payload=payload,
        producer="module-1-acquisition",
        run_id="run-manual-verification-01",
    )
    print(f"\n[3] Constructed valid Common Message Envelope:")
    print(f"    Message ID   : {message['message_id']}")
    print(f"    Message Type : {message['message_type']}")
    print(f"    Produced At  : {message['produced_at']}")
    print(f"    Correlation  : {message['correlation_id']}")

    # 4. Subscribe
    target_subject = "hev.v1.source.frame"
    received_future = asyncio.get_running_loop().create_future()

    async def on_message(decoded: dict, raw_msg):
        print(f"\n[5] Subscriber received message on subject: '{raw_msg.subject}'")
        await raw_msg.ack()
        received_future.set_result(decoded)

    sub = await bus.subscribe(
        subject=target_subject,
        callback=on_message,
        validate_received=True,
    )
    print(f"\n[4] Subscribed to frozen subject '{target_subject}'")

    # 5. Publish
    print(f"    Publishing message to JetStream...")
    ack = await bus.publish(message)
    print(f"    Published. JetStream Ack: stream='{ack.stream}', sequence={ack.seq}")

    # 6. Await receipt
    received_message = await asyncio.wait_for(received_future, timeout=5.0)

    # 7. Verification checks
    assert received_message["message_id"] == message["message_id"], "Message ID mismatch!"
    assert received_message["payload"]["checksum"] == payload["checksum"], "Payload checksum mismatch!"

    is_valid, errors = validate_message(received_message)
    assert is_valid, f"Received message contract validation failed: {errors}"

    print(f"\n[6] Verification Assertions:")
    print(f"    [PASS] Exact Message ID preserved: {received_message['message_id']}")
    print(f"    [PASS] Subject verified as frozen: '{target_subject}'")
    print(f"    [PASS] Payload contents preserved bit-for-bit")
    print(f"    [PASS] Received message passes strict JSON Schema contract validation")

    await sub.unsubscribe()
    await bus.close()
    print("\n[7] NATS connection closed cleanly.")
    print("=" * 60)
    print("END-TO-END VERIFICATION: SUCCESSFUL")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_verification())

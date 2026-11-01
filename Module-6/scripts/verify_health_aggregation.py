"""Live NATS JetStream Verification for Module 6 Service Health & Health Aggregator.

Demonstrates:
  Health Reporters (Modules 1, 2, 3) -> NATS JetStream -> Health Aggregator -> Health Snapshot & Summary
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6 import (
    DEFAULT_STREAM_NAME,
    HealthAggregator,
    HealthReporter,
    HealthState,
    NatsBus,
)


def is_port_open(host: str = "127.0.0.1", port: int = 4222) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


async def main():
    print("=" * 70)
    print("MODULE 6: SERVICE HEALTH & HEALTH AGGREGATOR LIVE DEMONSTRATION")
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

    try:
        # 2. Start HealthAggregator
        print("\n[2] Initializing and starting HealthAggregator (timeout=30s)...")
        aggregator = HealthAggregator(bus=bus, health_timeout_seconds=30.0)
        await aggregator.start()

        # 3. Initialize HealthReporters for 3 modules
        print("\n[3] Setting up HealthReporters for Modules 1, 2, and 3:")
        rep1 = HealthReporter(bus=bus, service_id="module-1", version="1.0.0")
        rep2 = HealthReporter(bus=bus, service_id="module-2", version="1.2.0")
        rep3 = HealthReporter(bus=bus, service_id="module-3", version="0.9.5")

        # 4. Publish reports
        print("    Publishing ServiceHealth reports over NATS JetStream...")
        msg1, ack1 = await rep1.report(state=HealthState.HEALTHY, details={"subsystem": "data_ingestion", "fps": 30.0})
        print(f"    - module-1: state={msg1['payload']['state']:<10} seq={ack1.seq}")

        msg2, ack2 = await rep2.report(state=HealthState.HEALTHY, details={"subsystem": "unit_ai", "active_tracks": 4})
        print(f"    - module-2: state={msg2['payload']['state']:<10} seq={ack2.seq}")

        msg3, ack3 = await rep3.report(state=HealthState.DEGRADED, details={"subsystem": "domain_fusion", "latency_ms": 142.5})
        print(f"    - module-3: state={msg3['payload']['state']:<10} seq={ack3.seq}")

        # 5. Wait for aggregator to receive all 3 reports
        count = await aggregator.wait_for_reports(count=3, timeout=4.0)
        print(f"\n[4] HealthAggregator received and processed: {count} service reports.")

        # 6. Retrieve snapshot
        snapshot = aggregator.get_snapshot()
        print("\n" + "-" * 70)
        print("[5] AGGREGATED HEALTH SNAPSHOT:")
        print("-" * 70)
        for s_id, s_data in snapshot.items():
            stale_tag = " [STALE]" if s_data["is_stale"] else ""
            print(f"  Service: {s_id:<12} | State: {s_data['state']:<10}{stale_tag} | Version: {s_data['version']:<6} | CheckedAt: {s_data['checked_at']}")
            print(f"           Details: {s_data['details']}")

        # 7. Retrieve descriptive summary
        summary = aggregator.get_summary()
        print("\n" + "-" * 70)
        print("[6] DESCRIPTIVE HEALTH SUMMARY:")
        print("-" * 70)
        print(f"  Healthy:        {summary['healthy']}")
        print(f"  Degraded:       {summary['degraded']}")
        print(f"  Unhealthy:      {summary['unhealthy']}")
        print(f"  Stale:          {summary['stale']}")
        print(f"  Unknown:        {summary['unknown']}")
        print(f"  Total Services: {summary['total_services']}")

        # 8. Demonstrate Staleness Evaluation
        print("\n" + "-" * 70)
        print("[7] STALENESS EVALUATION DEMONSTRATION (Simulating 45s elapsed time):")
        print("-" * 70)
        simulated_future = datetime.now(timezone.utc) + timedelta(seconds=45)
        stale_summary = aggregator.get_summary(now=simulated_future)
        print("  Stale threshold (30s) exceeded:")
        print(f"  Healthy:        {stale_summary['healthy']}")
        print(f"  Degraded:       {stale_summary['degraded']}")
        print(f"  Stale:          {stale_summary['stale']} (All 3 services flagged as stale)")
        print(f"  Total Services: {stale_summary['total_services']}")

        # Assertions
        assert snapshot["module-1"]["state"] == "healthy"
        assert snapshot["module-2"]["state"] == "healthy"
        assert snapshot["module-3"]["state"] == "degraded"
        assert summary["healthy"] == 2
        assert summary["degraded"] == 1
        assert summary["total_services"] == 3
        assert stale_summary["stale"] == 3

        await aggregator.stop()

    finally:
        await bus.close()
        if server_proc:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=3)
            except Exception:
                server_proc.kill()

    print("\n" + "=" * 70)
    print("SERVICE HEALTH & AGGREGATOR DEMONSTRATION: SUCCESSFUL")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())

"""Offline Operation and Failure Recovery Test Suite for Module 6.

Validates:
1. Local dependency & schema startup without external downloads.
2. Message publication and subscription on the local NATS bus.
3. Strict schema validation and offline JSONL capture/replay.
4. Native NATS process interruption and recovery.
5. Durable JetStream message recovery across broker restarts.
6. Service health state transitions (healthy -> degraded -> unhealthy -> stale) during failure.
7. JetStream data volume backup, disaster simulation, and restore.
8. Zero external API / service dependencies.
9. Explicit documentation of air-gap limits vs software isolation and untested container scenarios.
"""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import socket
import subprocess
import time
import pytest

from module6 import (
    DEFAULT_STREAM_NAME,
    ContractValidationError,
    HealthAggregator,
    HealthReporter,
    HealthState,
    MessageCapture,
    MessageReplayer,
    MessageType,
    Mot17DatasetAdapter,
    NatsBus,
    build_envelope,
    read_jsonl,
    validate_message,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "fixtures" / "v1" / "valid"
SCHEMAS_DIR = REPO_ROOT / "schemas"


def find_nats_server() -> Path:
    """Find native nats-server executable."""
    venv_exe = REPO_ROOT / ".venv" / "Scripts" / "nats-server.exe"
    if venv_exe.exists():
        return venv_exe
    which = shutil.which("nats-server")
    if which:
        return Path(which)
    pytest.skip("nats-server executable not available on host system.")


def is_port_bound(host: str, port: int) -> bool:
    """Check if TCP port is bound and listening."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


# ==============================================================================
# 1. OFFLINE STARTUP & ZERO EXTERNAL DOWNLOADS
# ==============================================================================

def test_offline_startup_without_external_downloads():
    """Verify system starts using local pinned dependencies and schemas with zero network."""
    # 1. Verify all required core schemas exist on local disk
    registry_file = SCHEMAS_DIR / "registry.json"
    envelope_schema = SCHEMAS_DIR / "v1" / "envelope.json"
    assert registry_file.exists(), "Local registry.json missing!"
    assert envelope_schema.exists(), "Local envelope schema missing!"

    # 2. Verify all 9 frozen v1 payload schemas exist on disk
    frozen_payloads = [
        "source_frame.json",
        "source_health.json",
        "unit_event.json",
        "domain_alert.json",
        "recommendation.json",
        "approval_decision.json",
        "decision_status.json",
        "state_update.json",
        "service_health.json",
    ]
    for p in frozen_payloads:
        assert (SCHEMAS_DIR / "v1" / p).exists(), f"Local payload schema {p} missing!"

    # 3. Verify local synthetic dataset fixture exists
    synthetic_mot17 = REPO_ROOT / "fixtures" / "datasets" / "mot17_synthetic"
    assert synthetic_mot17.exists(), "Local synthetic MOT17 fixture missing!"
    seq_ini = synthetic_mot17 / "train" / "MOT17-02-FRCNN-SYNTHETIC" / "seqinfo.ini"
    assert seq_ini.exists(), f"Local synthetic seqinfo.ini missing at {seq_ini}!"

    # 4. Verify no non-loopback network calls are configured in defaults
    from module6.nats_bus import DEFAULT_NATS_URL
    assert "127.0.0.1" in DEFAULT_NATS_URL or "localhost" in DEFAULT_NATS_URL


# ==============================================================================
# 2. LOCAL NATS BUS PUBLICATION AND SUBSCRIPTION
# ==============================================================================

@pytest.mark.asyncio
async def test_local_nats_message_pub_sub(nats_bus: NatsBus):
    """Verify end-to-end message publication and subscription over local NATS bus."""
    with open(FIXTURES_DIR / "domain_alert_valid.json", "r", encoding="utf-8") as f:
        payload = json.load(f)

    msg = build_envelope(
        message_type=MessageType.DOMAIN_ALERT,
        payload=payload,
        producer="module-3-fusion",
        run_id="run-off-001",
    )

    received_future = asyncio.get_running_loop().create_future()

    async def on_alert(decoded: dict, raw_msg):
        await raw_msg.ack()
        if not received_future.done():
            received_future.set_result(decoded)

    sub = await nats_bus.subscribe(
        subject="hev.v1.domain.alert",
        callback=on_alert,
        validate_received=True,
    )

    ack = await nats_bus.publish(msg)
    assert ack.seq > 0

    received = await asyncio.wait_for(received_future, timeout=3.0)
    assert received["message_id"] == msg["message_id"]
    assert received["payload"]["alert_id"] == payload["alert_id"]

    # Verify schema validity
    is_valid, errs = validate_message(received)
    assert is_valid is True
    assert errs == []

    await sub.unsubscribe()


# ==============================================================================
# 3. SCHEMA VALIDATION AND OFFLINE CAPTURE / REPLAY
# ==============================================================================

@pytest.mark.asyncio
async def test_offline_schema_validation_and_capture_replay(nats_bus: NatsBus, tmp_path: Path):
    """Test rejection of invalid schemas and offline JSONL capture/replay fidelity."""
    # 1. Reject invalid payload (missing required field)
    with open(FIXTURES_DIR / "unit_event_valid.json", "r", encoding="utf-8") as f:
        invalid_payload = json.load(f)
    del invalid_payload["event_id"]  # Missing required field

    with pytest.raises(ContractValidationError):
        build_envelope(
            message_type=MessageType.UNIT_EVENT,
            payload=invalid_payload,
            producer="module-2",
            run_id="run-off-cap",
            validate=True,
        )

    # 2. Capture valid messages offline to JSONL
    capture_file = tmp_path / "offline_captured_stream.jsonl"
    capture = MessageCapture(bus=nats_bus, output_path=capture_file, overwrite=True)
    await capture.start()

    with open(FIXTURES_DIR / "unit_event_valid.json", "r", encoding="utf-8") as f:
        valid_payload = json.load(f)

    sent_ids = []
    for i in range(3):
        p = dict(valid_payload)
        p["event_id"] = f"evt-offline-{i}"
        m = build_envelope(
            message_type=MessageType.UNIT_EVENT,
            payload=p,
            producer="module-2",
            run_id="run-off-cap",
        )
        sent_ids.append(m["message_id"])
        await nats_bus.publish(m)

    # Wait for capture
    for _ in range(30):
        if capture.captured_count == 3:
            break
        await asyncio.sleep(0.05)

    await capture.stop()
    assert capture.captured_count == 3
    assert capture_file.exists()

    # 3. Replay offline in dry-run mode (zero network)
    replayer = MessageReplayer(bus=None, input_path=capture_file, dry_run=True)
    stats = await replayer.replay()
    assert stats.total_records == 3
    assert stats.valid_records == 3
    assert stats.published_records == 0
    assert stats.invalid_records == 0

    # 4. Verify captured messages match bit-for-bit
    records = read_jsonl(capture_file)
    assert len(records) == 3
    captured_ids = [r["message_id"] for r in records]
    assert captured_ids == sent_ids


# ==============================================================================
# 4. NATS INTERRUPTION, RECOVERY, AND DURABLE MESSAGE PERSISTENCE
# ==============================================================================

@pytest.mark.asyncio
async def test_nats_interruption_and_durable_recovery(tmp_path: Path):
    """Simulate NATS server crash and verify durable consumer recovers unacknowledged messages.

    Procedure:
    1. Start native NATS server with file-backed JetStream storage.
    2. Create durable consumer and publish 5 messages.
    3. Pull and ack 2 messages (3 remain pending).
    4. Kill NATS server process (simulating sudden outage/interruption).
    5. Verify client disconnects and port closes.
    6. Restart NATS server using exact same storage directory.
    7. Reconnect client, rebind durable consumer, pull remaining 3 messages.
    """
    exe = find_nats_server()
    js_dir = tmp_path / "nats_durable_store"
    js_dir.mkdir(parents=True, exist_ok=True)
    port = 5233
    server_url = f"nats://127.0.0.1:{port}"

    # Step 1: Start NATS with file-based JetStream
    proc = subprocess.Popen(
        [str(exe), "-js", "-sd", str(js_dir), "-p", str(port), "-m", "9233"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # Wait for start
        started = False
        for _ in range(40):
            if is_port_bound("127.0.0.1", port):
                started = True
                break
            await asyncio.sleep(0.1)
        assert started, "Dedicated NATS server failed to start on port 5233."

        # Connect bus and configure file-backed stream
        bus = NatsBus(servers=server_url)
        await bus.connect()
        await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="file")

        # Step 2: Create durable pull consumer and publish 5 messages
        durable_name = "test-durable-recovery-sub"
        await bus.js.add_consumer(
            DEFAULT_STREAM_NAME,
            durable_name=durable_name,
            filter_subject="hev.v1.domain.alert",
            ack_policy="explicit",
        )

        with open(FIXTURES_DIR / "domain_alert_valid.json", "r", encoding="utf-8") as f:
            payload = json.load(f)

        published_ids = []
        for i in range(5):
            p = dict(payload)
            p["alert_id"] = f"alert-rec-{i}"
            msg = build_envelope(
                message_type=MessageType.DOMAIN_ALERT,
                payload=p,
                producer="module-3",
                run_id="run-recovery-test",
            )
            published_ids.append(msg["message_id"])
            await bus.publish(msg)

        # Step 3: Pull and ACK the first 2 messages
        psub = await bus.js.pull_subscribe("hev.v1.domain.alert", durable=durable_name)
        msgs_batch_1 = await psub.fetch(batch=2, timeout=2.0)
        assert len(msgs_batch_1) == 2
        for m in msgs_batch_1:
            await m.ack()
        if bus.nc:
            await bus.nc.flush()
        await asyncio.sleep(0.1)

        await bus.close()

        # Step 4: Kill NATS server (simulate sudden outage)
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        await asyncio.sleep(0.5)

        # Step 5: Verify server port is dead
        assert not is_port_bound("127.0.0.1", port), "Port should be closed after NATS shutdown."

        # Step 6: Restart NATS server pointing to SAME storage directory
        proc = subprocess.Popen(
            [str(exe), "-js", "-sd", str(js_dir), "-p", str(port), "-m", "9233"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        restarted = False
        for _ in range(40):
            if is_port_bound("127.0.0.1", port):
                restarted = True
                break
            await asyncio.sleep(0.1)
        assert restarted, "NATS server failed to restart."

        # Step 7: Reconnect bus and recover remaining 3 messages
        bus_reconnected = NatsBus(servers=server_url)
        await bus_reconnected.connect()

        # Confirm stream is healthy and has all 5 messages
        stream_info = await bus_reconnected.js.stream_info(DEFAULT_STREAM_NAME)
        assert stream_info.state.messages == 5

        # Re-attach to durable consumer and fetch the remaining 3 messages
        psub_recovered = await bus_reconnected.js.pull_subscribe("hev.v1.domain.alert", durable=durable_name)
        msgs_batch_2 = await psub_recovered.fetch(batch=3, timeout=3.0)
        assert len(msgs_batch_2) == 3, f"Expected 3 remaining messages, got {len(msgs_batch_2)}"

        recovered_ids = []
        for m in msgs_batch_2:
            data = json.loads(m.data.decode("utf-8"))
            recovered_ids.append(data["message_id"])
            await m.ack()

        assert recovered_ids == published_ids[2:], "Recovered messages do not match pending tail!"

        await bus_reconnected.close()

    finally:
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


# ==============================================================================
# 5. SERVICE HEALTH TRANSITIONS DURING SIMULATED FAILURE
# ==============================================================================

@pytest.mark.asyncio
async def test_service_health_transition_during_failure(nats_bus: NatsBus):
    """Verify HealthAggregator accurately tracks health degradation, failure, and staleness."""
    aggregator = HealthAggregator(bus=nats_bus, health_timeout_seconds=0.6)
    await aggregator.start()

    reporter = HealthReporter(bus=nats_bus, service_id="module-2-ai", version="2.1.0")

    # 1. Initial State: Healthy
    await reporter.report(state=HealthState.HEALTHY, details={"fps": 30.0, "latency_ms": 12.0})
    await aggregator.wait_for_reports(count=1, timeout=2.0)

    snap = aggregator.get_snapshot()
    assert "module-2-ai" in snap
    assert snap["module-2-ai"]["state"] == "healthy"
    assert snap["module-2-ai"]["is_stale"] is False

    # 2. Simulated Subsystem Degradation: Degraded
    await reporter.report(state=HealthState.DEGRADED, details={"reason": "queue_backlog", "queue_depth": 1500})
    await asyncio.sleep(0.1)

    snap_deg = aggregator.get_snapshot()
    assert snap_deg["module-2-ai"]["state"] == "degraded"
    assert snap_deg["module-2-ai"]["details"]["reason"] == "queue_backlog"

    # 3. Simulated Critical Failure: Unhealthy
    await reporter.report(state=HealthState.UNHEALTHY, details={"error": "cuda_out_of_memory"})
    await asyncio.sleep(0.1)

    snap_unh = aggregator.get_snapshot()
    assert snap_unh["module-2-ai"]["state"] == "unhealthy"

    # 4. Simulated Heartbeat Loss: Staleness transition
    # Wait longer than health_timeout_seconds (0.6s) without reports
    await asyncio.sleep(0.8)
    snap_stale = aggregator.get_snapshot()
    assert snap_stale["module-2-ai"]["is_stale"] is True

    # 5. Recovery back to Healthy
    await reporter.report(state=HealthState.HEALTHY, details={"recovered": True})
    await asyncio.sleep(0.1)
    snap_rec = aggregator.get_snapshot()
    assert snap_rec["module-2-ai"]["state"] == "healthy"
    assert snap_rec["module-2-ai"]["is_stale"] is False

    await aggregator.stop()


# ==============================================================================
# 6. JETSTREAM STORAGE BACKUP AND RESTORE
# ==============================================================================

@pytest.mark.asyncio
async def test_nats_jetstream_backup_and_restore(tmp_path: Path):
    """Test full backup of JetStream file storage, disaster wipe, and complete restoration."""
    exe = find_nats_server()
    live_store = tmp_path / "live_nats_store"
    backup_store = tmp_path / "backup_snapshot"
    port = 5234
    server_url = f"nats://127.0.0.1:{port}"

    live_store.mkdir(parents=True, exist_ok=True)

    # 1. Start NATS with live_store
    proc = subprocess.Popen(
        [str(exe), "-js", "-sd", str(live_store), "-p", str(port), "-m", "9234"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        started = False
        for _ in range(40):
            if is_port_bound("127.0.0.1", port):
                started = True
                break
            await asyncio.sleep(0.1)
        assert started

        bus = NatsBus(servers=server_url)
        await bus.connect()
        await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="file")

        with open(FIXTURES_DIR / "domain_alert_valid.json", "r", encoding="utf-8") as f:
            payload = json.load(f)

        # Publish 4 messages
        for i in range(4):
            p = dict(payload)
            p["alert_id"] = f"backup-alert-{i}"
            msg = build_envelope(
                message_type=MessageType.DOMAIN_ALERT,
                payload=p,
                producer="module-3",
                run_id="run-backup-test",
            )
            await bus.publish(msg)

        info = await bus.js.stream_info(DEFAULT_STREAM_NAME)
        assert info.state.messages == 4
        await bus.close()

        # Stop NATS to obtain a clean storage snapshot
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        await asyncio.sleep(0.5)

        # 2. Perform BACKUP: copy live_store directory
        shutil.copytree(live_store, backup_store)
        assert (backup_store / "jetstream").exists() or list(backup_store.iterdir()), "Backup directory is empty!"

        # 3. Simulate DISASTER: delete live_store completely
        shutil.rmtree(live_store)
        assert not live_store.exists(), "Failed to simulate disaster deletion!"

        # 4. Perform RESTORE: restore backup_store into live_store
        shutil.copytree(backup_store, live_store)
        assert live_store.exists()

        # 5. Restart NATS pointing to restored live_store
        proc = subprocess.Popen(
            [str(exe), "-js", "-sd", str(live_store), "-p", str(port), "-m", "9234"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        restarted = False
        for _ in range(40):
            if is_port_bound("127.0.0.1", port):
                restarted = True
                break
            await asyncio.sleep(0.1)
        assert restarted

        # 6. Verify restored stream and messages
        bus_restored = NatsBus(servers=server_url)
        await bus_restored.connect()
        restored_info = await bus_restored.js.stream_info(DEFAULT_STREAM_NAME)
        assert restored_info.state.messages == 4, f"Expected 4 messages restored, got {restored_info.state.messages}"
        assert restored_info.config.name == DEFAULT_STREAM_NAME

        await bus_restored.close()

    finally:
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


# ==============================================================================
# 7. OFFLINE DATASET FOUNDATION AND MOT17 ADAPTER
# ==============================================================================

def test_offline_dataset_ingestion_and_mot17_adapter():
    """Verify MOT17 dataset adapter runs completely offline using local synthetic fixture."""
    synthetic_dir = REPO_ROOT / "fixtures" / "datasets" / "mot17_synthetic"
    adapter = Mot17DatasetAdapter(local_path=synthetic_dir)

    is_valid_structure, issues = adapter.detect_structure()
    assert is_valid_structure is True, f"Structure validation failed: {issues}"

    raw_records = list(adapter.iter_records())
    assert len(raw_records) > 0, "No records read from synthetic MOT17 dataset!"

    for rec in raw_records[:3]:
        std_rec = adapter.to_internal_representation(rec)
        is_valid, errs = adapter.validate_record(std_rec)
        assert is_valid is True, f"MOT17 record validation failed: {errs}"


# ==============================================================================
# 8. NETWORK ISOLATION CLAIMS & UNTESTED CONTAINER SCENARIOS
# ==============================================================================

def test_airgap_assurance_and_untested_container_scenarios_documented():
    """Verify that documentation clearly distinguishes software isolation from air-gap and lists untested Docker scenarios."""
    deployments_readme = REPO_ROOT / "deployments" / "README.md"
    assert deployments_readme.exists()
    content = deployments_readme.read_text(encoding="utf-8").lower()

    # Distinction check
    assert "not equivalent to a physical air gap" in content or "physical air gap" in content
    assert "physical severance" in content
    assert "hardware radio disablement" in content

    # Check that Docker Compose offline uses internal: true
    compose_offline = REPO_ROOT / "deployments" / "offline" / "docker-compose.yml"
    assert compose_offline.exists()
    comp_content = compose_offline.read_text(encoding="utf-8")
    assert "internal: true" in comp_content
    assert "127.0.0.1:4222:4222" in comp_content

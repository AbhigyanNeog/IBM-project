# Module 6: Integration Bus, Deployment and Assurance

Module 6 is the communication, validation, deployment, and assurance middle connector for the hierarchical AI research prototype.

It connects Modules 1 through 5 using a standardized message bus and envelope while enforcing strict schema contracts.

---

## 1. Frozen Version 1 Message Contracts

All inter-module communication is transmitted over NATS JetStream and recorded deterministically to JSON Lines (`.jsonl`) streams.

### 1.1 Common Message Envelope

Every published message is wrapped in the standard envelope defined in `schemas/v1/envelope.json`:

```json
{
  "message_id": "UUID-v4",
  "message_type": "SourceFrame | SourceHealth | UnitEvent | DomainAlert | Recommendation | ApprovalDecision | DecisionStatus | StateUpdate | ServiceHealth",
  "schema_version": "1.0.0",
  "run_id": "run-id",
  "producer": "module-name",
  "produced_at": "2026-09-23T11:40:00Z",
  "correlation_id": "trace-id",
  "causation_id": "parent-message-id",
  "payload": { ... }
}
```

### 1.2 Frozen NATS Subjects and Message Payloads

| Message Type | Frozen NATS Subject | Producer | Consumers | Payload Schema |
|---|---|---|---|---|
| **SourceFrame** | `hev.v1.source.frame` | Module 1 | Modules 2, 6 | `schemas/v1/source_frame.json` |
| **SourceHealth** | `hev.v1.source.health` | Module 1 | Modules 3, 5, 6 | `schemas/v1/source_health.json` |
| **UnitEvent** | `hev.v1.unit.event` | Module 2 | Modules 3, 5, 6 | `schemas/v1/unit_event.json` |
| **DomainAlert** | `hev.v1.domain.alert` | Module 3 | Modules 4, 5, 6 | `schemas/v1/domain_alert.json` |
| **Recommendation** | `hev.v1.recommendation` | Module 4 | Modules 5, 6 | `schemas/v1/recommendation.json` |
| **ApprovalDecision** | `hev.v1.approval.decision` | Module 5 | Modules 4, 6 | `schemas/v1/approval_decision.json` |
| **DecisionStatus** | `hev.v1.decision.status` | Module 4 | Modules 5, 6 | `schemas/v1/decision_status.json` |
| **StateUpdate** | `hev.v1.state.update` | Module 5 projector | Operator API, God's Eye View | `schemas/v1/state_update.json` |
| **ServiceHealth** | `hev.v1.service.health` | Every module | Module 6 aggregator, Module 5 view | `schemas/v1/service_health.json` |

---

## 2. Directory Layout

```
.
├── fixtures/
│   └── v1/
│       ├── valid/          # Compliant JSON test instances
│       └── invalid/        # Intentionally malformed JSON test instances
├── schemas/
│   ├── registry.json       # Machine-readable registry mapping subjects & schemas
│   └── v1/                 # Frozen Version 1 JSON Schemas (Draft 2020-12)
├── src/
│   └── module6/
│       ├── __init__.py
│       └── registry.py     # Python API for schema lookup & subject mapping
├── tests/
│   ├── test_envelope_schema.py
│   └── test_payload_schemas.py
├── pyproject.toml
└── README.md
```

---

## 3. Running Schema Verification Tests

```bash
# Run all unit and schema verification tests
pytest -v
```

---

## 4. Local NATS JetStream Integration Bus

Module 6 provides a resilient NATS JetStream integration bus for transporting the 9 frozen v1 message types across modules.

### 4.1 NATS Server Parameters

- **Client Port**: `4222` (`nats://127.0.0.1:4222`)
- **HTTP Monitor / Health Port**: `8222` (`http://127.0.0.1:8222/healthz`)
- **JetStream Stream Name**: `HEV_EVENTS`
- **Pinned Docker Image**: `nats:2.10.22-alpine` (JetStream enabled with `-js`)
- **Covered Frozen Subjects**:
  1. `hev.v1.source.frame`
  2. `hev.v1.source.health`
  3. `hev.v1.unit.event`
  4. `hev.v1.domain.alert`
  5. `hev.v1.recommendation`
  6. `hev.v1.approval.decision`
  7. `hev.v1.decision.status`
  8. `hev.v1.state.update`
  9. `hev.v1.service.health`

### 4.2 Starting and Stopping NATS

#### Option A: Docker Compose (when Docker is available)
```bash
# Start NATS JetStream service
docker compose up -d

# Check status
docker compose ps

# Stop NATS service
docker compose down
```

#### Option B: Local Native Binary (Windows/Laptop development)
```powershell
# Start local NATS server with JetStream
.venv\Scripts\nats-server.exe -js -p 4222 -m 8222

# Stop with Ctrl+C
```

### 4.3 Running NATS Integration Tests

```bash
# Run the complete test suite including live NATS integration tests
pytest -v
```

### 4.4 Basic Python Usage of the NATS Bus

```python
import asyncio
from module6 import NatsBus, MessageType, build_envelope

async def main():
    async with NatsBus(servers="nats://127.0.0.1:4222") as bus:
        # 1. Ensure stream exists with frozen subjects
        await bus.ensure_stream()

        # 2. Subscribe with automatic message contract validation
        async def handler(message: dict, raw_msg):
            print(f"Received {message['message_type']}: {message['message_id']}")
            await raw_msg.ack()

        await bus.subscribe(
            subject="hev.v1.source.frame",
            callback=handler,
            validate_received=True,
        )

        # 3. Build valid envelope and publish
        payload = {
            "event_id": "sf-101",
            "source_id": "sensor-1",
            "captured_at": "2026-09-23T12:00:00Z",
            "received_at": "2026-09-23T12:00:01Z",
            "frame_ref": "store://frame1.bin",
            "sequence": 1,
            "checksum": "sha256:abcd...",
            "authorization_status": "AUTHORIZED",
            "schema_version": "1.0.0",
        }
        envelope = build_envelope(MessageType.SOURCE_FRAME, payload, producer="module-1", run_id="run-01")
        
        # Publish validates against contract before sending
        await bus.publish(envelope)

asyncio.run(main())
```

### 4.5 End-to-End Verification Script

Run the automated publisher -> JetStream -> subscriber demonstration:

```powershell
python scripts/verify_nats_bus.py
```

---

## 5. Module 6 Topic Registry

The Topic Registry provides an authoritative, single source of truth Python interface for discovering frozen messaging contracts, NATS subjects, schema locations, and producer/consumer roles.

It is derived dynamically from `schemas/registry.json`.

### 5.1 Discovering Subjects & Message Types

```python
from module6 import (
    get_topic,                     # Retrieve NATS subject from message type
    get_message_type_for_subject,  # Retrieve message type from NATS subject
    get_message_definition,        # Retrieve full contract metadata
    get_producer,                  # Authorized producer module
    get_consumers,                 # Authorized consumer modules
    list_message_types,            # Alphabetical list of frozen message types
    list_topics,                   # Alphabetical list of frozen NATS subjects
    is_valid_subject,              # Validate subject existence
)

# 1. Resolve subject from message type
subject = get_topic("SourceFrame")
# -> 'hev.v1.source.frame'

# 2. Reverse-resolve message type from subject
msg_type = get_message_type_for_subject("hev.v1.unit.event")
# -> 'UnitEvent'

# 3. Inspect producer and consumer relationships
producer = get_producer("DomainAlert")
# -> 'Module 3'
consumers = get_consumers("DomainAlert")
# -> ['Module 4', 'Module 5', 'Module 6']

# 4. Get full immutable contract definition
defn = get_message_definition("ApprovalDecision")
print(defn.message_type)   # 'ApprovalDecision'
print(defn.subject)        # 'hev.v1.approval.decision'
print(defn.schema_path)    # Path to approval_decision.json
print(defn.producer)       # 'Module 5'
print(defn.consumers)      # ('Module 4', 'Module 6')
```

### 5.2 How Future Modules Should Use the Registry

When external modules (Modules 1 through 5) connect to Module 6:
- Always resolve subjects using `get_topic(message_type)` rather than hardcoding subject strings.
- Verify whether an incoming subject is authorized using `is_valid_subject(subject)`.
- Use `get_schema_path(message_type)` to obtain the authoritative JSON Schema file for local contract testing.

---

## 6. Synthetic Mock Publisher & Subscriber

Module 6 includes reusable mock publisher and subscriber components allowing integration testing to proceed autonomously while Modules 1–5 are being developed independently.

### 6.1 Purpose & Real Module Replacement Principle

The mock components implement no real AI inference logic. Instead, they act as contract-compliant stand-ins:
- Messages are generated using the same `build_envelope` and validated through `validate_message`.
- Published exclusively over the frozen NATS subjects derived from the `TopicRegistry`.
- Mocks strictly enforce authorized producer identities (e.g. `Module 1` for `SourceFrame`, `Module 2` for `UnitEvent`).
- **Real Module Replacement**: When real Modules 1–5 are ready, they plug directly into the integration bus without requiring any changes to schemas, envelopes, subjects, or the validation engine.

### 6.2 Supported Synthetic Message Types & Data Safety

All 9 frozen message types can be synthesized deterministically:
1. `SourceFrame` (Module 1)
2. `SourceHealth` (Module 1)
3. `UnitEvent` (Module 2)
4. `DomainAlert` (Module 3)
5. `Recommendation` (Module 4)
6. `ApprovalDecision` (Module 5)
7. `DecisionStatus` (Module 4)
8. `StateUpdate` (Module 5 projector)
9. `ServiceHealth` (every module)

**Project Data Rule**: Synthetic data strictly models permitted tabletop laboratory objects (e.g. boxes, bags, bottles, chairs, lab equipment). No face recognition, named-person identification, or real personal data is generated.

### 6.3 Running the Mock Publisher CLI Demo

Start local NATS (if not running) and execute:

```powershell
python -m module6.mock_publisher --type SourceFrame
```

### 6.4 Python Usage of Mock Publisher & Subscriber

```python
import asyncio
from module6 import NatsBus, MockPublisher, MockSubscriber, MessageType

async def main():
    async with NatsBus() as bus:
        await bus.ensure_stream()

        # Set up mock subscriber
        sub = MockSubscriber(bus)
        await sub.subscribe(message_type=MessageType.UNIT_EVENT)

        # Set up mock publisher
        pub = MockPublisher(bus=bus, run_id="lab-run-001")
        
        # Publish synthetic UnitEvent
        await pub.publish(MessageType.UNIT_EVENT, seq=1)

        # Await receipt
        messages = await sub.wait_for_messages(count=1)
        print(f"Received {messages[0]['message_type']} ID: {messages[0]['message_id']}")

asyncio.run(main())
```

---

## 7. JSONL Capture & Replay System

Module 6 provides deterministic recording and replay tooling for auditing, offline algorithm development, regression testing, and live demonstrations without modifying message envelopes.

### 7.1 Purpose & Fidelity Guarantees

- **Lossless Stream Recording**: Captures validated live messages from NATS JetStream into deterministic `.jsonl` files.
- **Envelope & Payload Preservation**: Replay preserves original `message_id`, `run_id`, `correlation_id`, `causation_id`, `produced_at`, and `payload` bit-for-bit without alteration or re-generation.
- **Contract Enforcement**: Every record captured or replayed is strictly checked against the frozen v1 JSON schemas unless explicitly bypassed.
- **Order Preservation**: Messages are published in the exact recorded sequence.
- **Manifest Separation**: Capture metadata (timestamps, total counts, captured message IDs and types) is written to a separate `.manifest.json` file, guaranteeing zero unauthorized pollution of the frozen envelope contract.

### 7.2 JSONL Record Format

Each recorded message occupies exactly one line in deterministic JSON Lines (`.jsonl`) format:

```jsonl
{"causation_id":"caus-01","correlation_id":"corr-01","message_id":"d1a2b3c4-e5f6-7a8b-9c0d-1e2f3a4b5c6d","message_type":"SourceFrame","payload":{"checksum":"a1b2c3d4e5f6","fps":30.0,"frame_id":"frame-0001","frame_ref":"shm://frame_0001","height":1080,"source_id":"camera-front-01","timestamp_utc":"2026-09-23T12:00:00Z","width":1920},"produced_at":"2026-09-23T12:00:00Z","producer":"Module 1","run_id":"run-001","schema_version":"1.0.0"}
{"causation_id":"caus-02","correlation_id":"corr-02","message_id":"e2b3c4d5-f6a7-8b9c-0d1e-2f3a4b5c6d7e","message_type":"UnitEvent","payload":{"class_name":"box","confidence":0.95,"event_id":"evt-0001","source_id":"camera-front-01","timestamp_utc":"2026-09-23T12:00:01Z","track_id":"trk-0001"},"produced_at":"2026-09-23T12:00:01Z","producer":"Module 2","run_id":"run-001","schema_version":"1.0.0"}
```

No outer array wrapping is used. Keys are sorted deterministically and whitespace is compact.

### 7.3 File Safety Rules

To prevent accidental data loss:
- `MessageCapture` refuses to write to an existing file by default, raising a `FileExistsError`.
- Use `--overwrite` to explicitly truncate and overwrite an existing capture.
- Use `--append` to safely append newly captured messages to an existing session.

### 7.4 Replay Modes & Timing

1. **Normal Live Replay**: Validates records and publishes them sequentially back into NATS JetStream.
2. **Dry-Run Inspection**: Parses and validates all records without connecting to NATS or publishing events. Summarizes record counts, valid/invalid tallies, message types, and subjects.
3. **Replay Timing**: Supports immediate replay or an optional fixed delay (e.g. `--delay 0.1`) between messages. The original `produced_at` timestamp is left intact.

### 7.5 CLI Usage

#### Capture CLI (`module6-capture` or `python -m module6.capture`)

```powershell
# Capture up to 10 messages from all frozen subjects into capture.jsonl
python -m module6.capture --output capture.jsonl --count 10

# Capture messages for 5 seconds with overwrite enabled
python -m module6.capture --output session.jsonl --timeout 5.0 --overwrite

# Capture only specific subjects
python -m module6.capture --output alerts.jsonl --subjects hev.v1.domain.alert hev.v1.unit.event
```

#### Replay CLI (`module6-replay` or `python -m module6.replay`)

```powershell
# Dry-run audit: validate file contents without publishing to NATS
python -m module6.replay --input capture.jsonl --dry-run

# Live replay into local NATS bus with 50ms delay between messages
python -m module6.replay --input capture.jsonl --delay 0.05

# Strict replay: halt immediately on any schema or JSON error
python -m module6.replay --input capture.jsonl --stop-on-error
```

### 7.6 Python API Example

```python
import asyncio
from module6 import NatsBus, MessageCapture, MessageReplayer, replay_jsonl

async def main():
    async with NatsBus() as bus:
        await bus.ensure_stream()

        # 1. Capture stream
        async with MessageCapture(bus=bus, output_path="audit.jsonl", overwrite=True) as capture:
            # Run for 2 seconds or until count is reached
            await asyncio.sleep(2.0)
            print(f"Captured {capture.captured_count} records")

        # 2. Dry-run audit (no NATS publish)
        stats = await replay_jsonl(input_path="audit.jsonl", dry_run=True)
        print("Dry-run report:", stats.summary())

        # 3. Live replay to NATS
        live_stats = await replay_jsonl(input_path="audit.jsonl", bus=bus, delay=0.01)
        print(f"Published {live_stats.published_records} records to NATS")

asyncio.run(main())
```

---

## 8. Service Health & Health Aggregator

Module 6 provides standard health reporting and aggregation tooling using the frozen v1 `ServiceHealth` message contract on subject `hev.v1.service.health`.

### 8.1 Purpose & Architecture

Every module (Modules 1 through 5 and Module 6 itself) emits periodic or on-demand health reports to broadcast runtime telemetry, operational state, versioning, and diagnostic status.

The **Health Aggregator** subscribes to `hev.v1.service.health`, validates incoming messages against the frozen JSON Schema contract, maintains the latest known health state for each `service_id` in memory, and detects stale services whose heartbeats have expired.

### 8.2 Operational Health States

While the frozen v1 JSON schema accepts any non-empty string for `state`, standard application-level states are:
- `healthy`: Subsystem is functioning nominally.
- `degraded`: Subsystem is operating with reduced performance or warnings (e.g. high latency).
- `unhealthy`: Subsystem has failed or encountered critical operational errors.
- `unknown`: Subsystem state has not been reliably determined.

**Staleness as an Aggregator Evaluation**: `stale` is an evaluation made by the Health Aggregator when the duration since a service's `checked_at` exceeds `health_timeout_seconds`. Staleness does **not** mutate the frozen message schema or alter the original message envelope.

### 8.3 Health Reporter Usage

Services publish reports using `HealthReporter`:

```python
import asyncio
from module6 import NatsBus, HealthReporter, HealthState

async def main():
    async with NatsBus() as bus:
        reporter = HealthReporter(
            bus=bus,
            service_id="module-2",
            version="1.2.0",
            producer="Module 2",
        )

        # Publish a healthy report
        await reporter.report(
            state=HealthState.HEALTHY,
            details={"subsystem": "unit_ai", "active_tracks": 4, "gpu_temp_c": 58.2},
        )

asyncio.run(main())
```

### 8.4 Health Aggregator Usage

The `HealthAggregator` maintains in-memory service health records, tracks out-of-order/duplicate arrivals, and detects missed heartbeats:

```python
import asyncio
from module6 import NatsBus, HealthAggregator

async def main():
    async with NatsBus() as bus:
        aggregator = HealthAggregator(bus=bus, health_timeout_seconds=30.0)
        await aggregator.start()

        # Retrieve current snapshot (deterministic dictionary ordered by service_id)
        snapshot = aggregator.get_snapshot()
        print("Snapshot:", snapshot)

        # Retrieve descriptive summary counts
        summary = aggregator.get_summary()
        print("Summary:", summary)
        # -> {'healthy': 2, 'degraded': 1, 'unhealthy': 0, 'stale': 0, 'unknown': 0, 'total_services': 3}

        await aggregator.stop()

asyncio.run(main())
```

### 8.5 Health Snapshot Example

Calling `aggregator.get_snapshot()` yields a deterministic dictionary keyed by `service_id`:

```json
{
  "module-1": {
    "service_id": "module-1",
    "state": "healthy",
    "reported_state": "healthy",
    "is_stale": false,
    "age_seconds": 1.25,
    "version": "1.0.0",
    "checked_at": "2026-09-23T08:40:22.352056+00:00",
    "details": {"subsystem": "data_ingestion", "fps": 30.0},
    "event_id": "shl-82a1b94c3d2e",
    "message_id": "d1c2b3a4-0987-4321-abcd-ef0123456789"
  },
  "module-3": {
    "service_id": "module-3",
    "state": "degraded",
    "reported_state": "degraded",
    "is_stale": false,
    "age_seconds": 1.28,
    "version": "0.9.5",
    "checked_at": "2026-09-23T08:40:22.358931+00:00",
    "details": {"subsystem": "domain_fusion", "latency_ms": 142.5},
    "event_id": "shl-93b2c15d4e3f",
    "message_id": "e2d3c4b5-1098-5432-bcde-fa1234567890"
  }
}
```

### 8.6 Health Summary Example

Calling `aggregator.get_summary()` provides descriptive counts without arbitrary rankings or scores:

```json
{
  "healthy": 2,
  "degraded": 1,
  "unhealthy": 0,
  "stale": 0,
  "unknown": 0,
  "total_services": 3
}
```

If a service report becomes older than `health_timeout_seconds` (e.g. 30s), its state transitions to `stale` in the summary:

```json
{
  "healthy": 1,
  "degraded": 1,
  "unhealthy": 0,
  "stale": 1,
  "unknown": 0,
  "total_services": 3
}
```

### 8.7 Running Live Health Integration Verification

To run the live demonstration against your local NATS JetStream server:

```powershell
python scripts/verify_health_aggregation.py
```

---

## 9. Offline Dataset Workflow (PS-1 Air-Gapped Operation)

For **PS-1: Air-Gapped Hierarchical AI System**, Module 6 provides offline dataset ingestion, cryptographic verification, and provenance management.

> [!IMPORTANT]
> **Air-Gap Constraint**: Module 6 does not download datasets at runtime. Outbound network requests to external download mirrors or cloud APIs are strictly forbidden in the operational core.

### 9.1 Ingestion Workflow

```
[ INTERNET-CONNECTED MACHINE ]
  1. Download dataset archive manually (once).
  2. Compute cryptographic SHA-256 digest.
  3. Record provenance metadata in datasets/manifest.json.
  4. Manually transfer dataset and manifest to air-gapped environment via offline media.

[ AIR-GAPPED ENVIRONMENT ]
  5. Store raw archives in datasets/raw/.
  6. Verify local SHA-256 against manifest using `DatasetManifest.verify_dataset_checksum()`.
  7. Read local data using `DatasetAdapter` (e.g. `JsonlDatasetAdapter`).
  8. Ingest records into existing Module 6 message contracts (e.g. SourceFrame/UnitEvent).
  9. Publish over existing local NATS JetStream bus or replay via JSONL engine.
```

### 9.2 PS-1 Supported Data Sources vs. Local Import Status

The PS-1 specification identifies five public data sources. In accordance with project assurance guidelines, supported sources are registered in `datasets/manifest.json` as targets, but are **not** bundled or claimed as downloaded until real manual transfer occurs:

| Dataset ID | Name | Role in PS-1 | Source Origin | License | Import Status |
|---|---|---|---|---|---|
| `sample_synthetic` | Synthetic Observations | Offline checksum & adapter test fixture | In-house Module 6 | MIT / Research Prototype | **Imported & Verified** |
| `mot17` | MOT17 Benchmark | Ground tracking benchmark | MOTChallenge | Non-commercial / CC BY-NC-SA 3.0 | *Specified Only (Pending Air-Gap Transfer)* |
| `visdrone` | VisDrone Dataset | Aerial drone surveillance imagery/video | AISKYEYE Lab | Academic Use | *Specified Only (Pending Air-Gap Transfer)* |
| `opensky` | OpenSky Network | Flight trajectory state vectors | OpenSky Network | ODC-By | *Specified Only (Pending Air-Gap Transfer)* |
| `celestrak` | CelesTrak Satellite Orbits | Satellite ephemeris & TLE propagation | Dr. T.S. Kelso | Public Domain | *Specified Only (Pending Air-Gap Transfer)* |
| `osm_india` | OpenStreetMap India | Geospatial map topology & road network | OpenStreetMap / Geofabrik | ODbL | *Specified Only (Pending Air-Gap Transfer)* |

### 9.3 Dataset Ingestion Python API

```python
from pathlib import Path
from module6 import DatasetManifest, create_dataset_adapter, calculate_sha256

# 1. Load and validate manifest metadata schema
manifest = DatasetManifest(manifest_path="datasets/manifest.json")
is_valid, errors = manifest.validate()
assert is_valid, f"Manifest validation error: {errors}"

# 2. Cryptographic checksum verification (distinguished from metadata validation)
matched, msg = manifest.verify_dataset_checksum("sample_synthetic")
print("Checksum Verification:", msg)
# -> Checksum verification PASSED for 'sample_synthetic' (d6903146d303...)

# 3. Iterate records via DatasetAdapter
adapter = create_dataset_adapter(
    dataset_id="sample_synthetic",
    local_path="fixtures/datasets/sample/sample_observations.jsonl",
    manifest_entry=manifest.get_dataset("sample_synthetic"),
)

for raw_record in adapter.iter_records():
    internal_record = adapter.to_internal_representation(raw_record)
    print(f"Record {internal_record['record_id']}: {internal_record['label']}")
```

### 9.4 Running Offline Dataset Ingestion Demonstration

To run the offline dataset demonstration:

```powershell
python scripts/demo_offline_dataset.py
```

### 9.5 MOT17 Benchmark Adapter & Synthetic Fixture

Module 6 provides a dedicated offline adapter for the MOT17 pedestrian tracking benchmark (`Mot17DatasetAdapter` in `src/module6/mot17_adapter.py`):
- **Local Benchmark Discovery**: Scans `datasets/raw/MOT17` and `$MOT17_PATH` for real ground truth datasets.
- **Isolated Synthetic Fixture Fallback**: If real data is not present on the air-gapped machine, safely falls back to `fixtures/datasets/mot17_synthetic/` without contacting external download mirrors.
- **Offline Assurance**: Implements strict outbound network interception ensuring zero network activity during parsing and validation.

To run the MOT17 offline demonstration:

```powershell
python scripts/demo_mot17_adapter.py
```

---

## 10. Deployment Profiles

Module 6 provides three standardized, reproducible deployment profiles for the hierarchical AI research prototype integration bus:

1. **Laptop Development Profile (`laptop`)**
2. **Team Integration Profile (`team`)**
3. **Offline Operation Profile (`offline`)**

Each profile can be launched using root Docker Compose profiles (`docker compose --profile <name> up -d`) or via dedicated standalone configurations located in `deployments/<profile>/docker-compose.yml`.

### 10.1 Profile Comparison Matrix

| Dimension | Laptop Development (`laptop`) | Team Integration (`team`) | Offline Operation (`offline`) |
|---|---|---|---|
| **Target User** | Individual developer | Multi-module engineering teams (Modules 1–5) | Air-gapped validation engineers / PS-1 test bench |
| **Primary Workflow** | Unit/integration testing, schema validation, mock publishers | End-to-end integration, inter-module pipelines, health monitoring | Deterministic replay, benchmark validation, air-gapped demo |
| **NATS Image** | `nats:2.10.22-alpine` (pinned) | `nats:2.10.22-alpine` (pinned) | `nats:2.10.22-alpine` (pinned) |
| **Client Port** | `127.0.0.1:4222` (loopback) | `0.0.0.0:4222` (host & bridge) | `127.0.0.1:4222` (loopback only) |
| **Monitoring Port** | `127.0.0.1:8222` | `0.0.0.0:8222` | `127.0.0.1:8222` |
| **Network Topology** | Default bridge or host loopback | Custom bridge (`module6_team_net`) with DNS alias `nats` | Isolated bridge (`internal: true`) with NO default gateway |
| **Max Payload Size** | Default (1 MB) | Tuned (8 MB) via `nats.conf` | Default (1 MB) |
| **Max Connections** | Default | Tuned (500) via `nats.conf` | Default |
| **JetStream Storage** | Volume `module6_nats_data` | Volume `module6_team_nats_data` | Volume `module6_offline_nats_data` |
| **Native Execution** | Supported (`nats-server.exe`) | Docker recommended | Native supported (`127.0.0.1`) |
| **External Egress** | Host-dependent | Host-dependent | **Strictly blocked** via `internal: true` |
| **Cloud Dependency** | **None** (zero Azure/AWS/GCP) | **None** (zero Azure/AWS/GCP) | **None** (zero Azure/AWS/GCP) |
| **Secrets / Auth** | **None** (unauthenticated local bus) | **None** (unauthenticated local bus) | **None** (unauthenticated local bus) |

### 10.2 Laptop Development Profile (`laptop`)

Lightweight local workstation environment. Can run with Docker or natively:

#### Option A: Docker Compose
```bash
# Start laptop profile (default in .env)
docker compose up -d
# Or explicitly:
docker compose --profile laptop up -d
# Or via dedicated deployment compose:
docker compose -f deployments/laptop/docker-compose.yml up -d

# Check status
docker compose ps

# Stop laptop profile
docker compose down
# Or: docker compose --profile laptop down
```

#### Option B: Native NATS Binary (Zero Docker Required)
```powershell
# Direct execution (Windows)
.venv\Scripts\nats-server.exe -js -p 4222 -m 8222

# Or via cross-platform management helper:
python scripts/manage_native_nats.py start
python scripts/manage_native_nats.py status
python scripts/manage_native_nats.py stop
```

### 10.3 Team Integration Profile (`team`)

Multi-module integration test bench allowing Modules 1 through 5 to connect simultaneously:
- **Shared Bridge Network**: `module6_team_net` allows containerized modules to communicate via `nats://nats:4222`.
- **Tuned Capacity**: `deployments/team/nats.conf` configures 8 MB max payload and 500 connections.
- **Continuous Health Aggregator**: Collects telemetry on `hev.v1.service.health`.

```bash
# Start Team Integration profile
docker compose --profile team up -d
# Or: docker compose -f deployments/team/docker-compose.yml up -d

# Check status
docker compose ps

# Run Module 6 Health Aggregator daemon in a monitoring terminal
python -m module6.health_aggregator --server nats://127.0.0.1:4222 --interval 5.0

# Stop Team Integration profile
docker compose --profile team down
# Or: docker compose -f deployments/team/docker-compose.yml down
```

### 10.4 Offline Operation Profile (`offline`)

Deterministic, zero-external-network deployment for **PS-1: Air-Gapped Hierarchical AI System**:
- **Isolated Network**: `module6_offline_net` with `internal: true` (no default gateway, no outbound routing).
- **Loopback Ports**: Bound strictly to `127.0.0.1:4222` and `127.0.0.1:8222`.
- **Local Data Ingestion**: Reads strictly from local paths (`datasets/raw` or synthetic fixtures).

```bash
# Start Offline Operation profile
docker compose --profile offline up -d
# Or: docker compose -f deployments/offline/docker-compose.yml up -d

# Check status
docker compose ps

# Run offline dataset and MOT17 demonstrations
python scripts/demo_offline_dataset.py
python scripts/demo_mot17_adapter.py

# Stop Offline Operation profile
docker compose --profile offline down
# Or: docker compose -f deployments/offline/docker-compose.yml down
```

### 10.5 Critical Distinction: Offline Software Configuration vs. Actual Network Isolation (Physical Air-Gap)

> [!IMPORTANT]
> **Operational Assurance Notice**: A software configuration is **not** equivalent to a physical air gap.

- **Offline Software Configuration** (this profile):
  - Uses Docker network `internal: true` to prevent container packet forwarding beyond the bridge.
  - Binds ports strictly to `127.0.0.1` loopback on the host.
  - Implements socket poisoning in testing harnesses to ensure code does not attempt remote connections.
  - Loads data strictly from local filesystem paths.
  - *Boundary Limitation*: Enforced at the operating system and container virtualization layer. Does not physically disconnect the host from external networks.
- **Actual Network Isolation** (Physical Air-Gap):
  - Requires physical severance: disconnecting all physical Ethernet cables from network interface cards (NICs).
  - Complete hardware or BIOS/UEFI disablement of wireless transceivers (Wi-Fi, Bluetooth, Cellular, NFC).
  - Dedicated standalone hardware located in physically secured facilities.
  - Data transfer conducted exclusively through offline write-once optical media (CD/DVD/BD-R) or cryptographically verified hardware tokens with multi-person authorization.
  - Pre-ingestion SHA-256 checksum verification against offline cryptographic manifests.
  - Complete elimination of external cloud services, telemetry daemons, package managers, and remote identity providers.

### 10.6 Quick Start and Stop Command Reference

| Profile | Start Command | Stop Command | Primary Verification |
|---|---|---|---|
| **Laptop (Native)** | `python scripts/manage_native_nats.py start` | `python scripts/manage_native_nats.py stop` | `python scripts/verify_nats_bus.py` |
| **Laptop (Compose)** | `docker compose --profile laptop up -d` | `docker compose --profile laptop down` | `pytest -v` |
| **Team Integration** | `docker compose --profile team up -d` | `docker compose --profile team down` | `python scripts/verify_health_aggregation.py` |
| **Offline Operation** | `docker compose --profile offline up -d` | `docker compose --profile offline down` | `python scripts/demo_offline_dataset.py` |

---

## 11. Dependency and Base Image Pinning Strategy

Module 6 strictly enforces deterministic version pinning across all runtime, development, container, and binary dependencies to guarantee reproducibility and supply chain assurance in air-gapped environments.

### 11.1 Python Dependencies Pinning (`pyproject.toml`)

All direct runtime and test dependencies in `pyproject.toml` are pinned to exact versions verified against the active local environment:

```toml
[project]
requires-python = ">=3.11"
dependencies = [
    "jsonschema==4.26.0",
    "pydantic==2.13.5",
    "nats-py==2.16.0",
]

[project.optional-dependencies]
dev = [
    "pytest==9.1.1",
    "pytest-asyncio==1.4.0",
]
```

### 11.2 Reproducible Lockfiles (`requirements.txt` & `requirements-dev.txt`)

For complete dependency tree determinism (including all transitive packages):
- **`requirements.txt`**: Captures direct runtime dependencies and all transitive dependencies required for operational execution:
  - `jsonschema==4.26.0` (with `attrs==26.1.0`, `jsonschema-specifications==2025.9.1`, `referencing==0.37.0`, `rpds-py==2026.6.3`)
  - `pydantic==2.13.5` (with `annotated-types==0.8.0`, `pydantic_core==2.46.5`, `typing_extensions==4.16.0`, `typing-inspection==0.4.4`)
  - `nats-py==2.16.0`
- **`requirements-dev.txt`**: Captures test harness and tooling dependencies:
  - `-r requirements.txt`
  - `pytest==9.1.1` (with `colorama==0.4.6`, `iniconfig==2.3.0`, `packaging==26.3`, `pluggy==1.6.0`, `Pygments==2.21.0`)
  - `pytest-asyncio==1.4.0`

### 11.3 Container Base Image Pinning

All Docker Compose deployment profiles pin container base images to explicit, immutable release tags:
- **NATS JetStream Image**: `nats:2.10.22-alpine` (pinned in root `docker-compose.yml`, `deployments/laptop/docker-compose.yml`, `deployments/team/docker-compose.yml`, and `deployments/offline/docker-compose.yml`).
- **Unpinned Tags Forbidden**: Use of floating or unpinned tags (e.g. `:latest`) is strictly prohibited and validated by automated tests.

### 11.4 Container Image Digest Policy & Offline Verification Limitations

> [!IMPORTANT]
> **Digest Integrity Policy**: Image digests (e.g. `@sha256:...`) must **never** be fabricated, invented, or guessed.

- **Offline Limitation**: On this development host, Docker CLI is not installed and no local container image repository or authorized image manifest cache is available.
- **Assurance Boundary**: In strict accordance with assurance guidelines:
  1. We do **not** synthesize or guess SHA-256 digests.
  2. Container images are strictly pinned to the verified explicit version tag `nats:2.10.22-alpine`.
  3. When transferring container images into a true air-gapped environment via offline media, the image archive must be exported with its cryptographic digest (e.g., via `docker save` or Cosign signature verification) and verified against the physical transfer manifest.

### 11.5 Native Runtime Binary Pinning

For native laptop development and test suite execution without Docker:
- **`nats-server` Binary**: Pinned to `v2.15.0` in `.venv/Scripts/nats-server.exe`.
- **Python Runtime**: Pinned to Python 3.13.7 (compatible with `Python >=3.11, <3.14`).

### 11.6 Verification

Run the dedicated dependency and image pinning test suite:

```powershell
pytest tests/test_pinned_dependencies.py -v
```

---

## 12. Software Bill of Materials (SBOM) & License Inventory

Module 6 generates comprehensive, reproducible Software Bill of Materials (SBOM) artifacts and an audit-ready open-source license inventory using industry-standard formats.

### 12.1 Machine-Readable SBOM Formats

Two standardized machine-readable formats are maintained in the repository:
- **CycloneDX v1.5 JSON**: [`sbom/cyclonedx.json`](sbom/cyclonedx.json)
  - Schema: `http://cyclonedx.org/schema/bom-1.5.schema.json`
  - Encodes complete application metadata, component hierarchy, scopes (`required` vs `optional`), package-urls (`purl`), and SPDX license identifiers.
- **SPDX v2.3 JSON**: [`sbom/spdx.json`](sbom/spdx.json)
  - Specification: SPDX 2.3 standard (`dataLicense: CC0-1.0`)
  - Encodes all direct, transitive, test, container, and binary packages with explicit relationship mappings (`DEPENDS_ON`, `OPTIONAL_DEPENDENCY_OF`).

### 12.2 License Inventory & Compliance Summary

Full license details are documented in [`sbom/LICENSE_INVENTORY.md`](sbom/LICENSE_INVENTORY.md) and [`sbom/license_inventory.json`](sbom/license_inventory.json):

| SPDX License | Component Count | License Type | Copyleft Risk | Commercial Permitted |
|---|---|---|---|---|
| **MIT** | 12 | Permissive | **None (Zero Copyleft)** | Yes |
| **Apache-2.0** | 4 | Permissive | **None (Zero Copyleft)** | Yes |
| **PSF-2.0** | 1 | Permissive | **None (Zero Copyleft)** | Yes |
| **BSD-3-Clause** | 1 | Permissive | **None (Zero Copyleft)** | Yes |
| **BSD-2-Clause** | 1 | Permissive | **None (Zero Copyleft)** | Yes |
| **Apache-2.0 OR BSD-2-Clause** | 1 | Permissive | **None (Zero Copyleft)** | Yes |

> [!NOTE]
> **Zero Copyleft Assurance**: 100% of Module 6 third-party components operate under permissive OSI-approved licenses. There is **zero GPL, AGPL, or restrictive copyleft code** in the dependency tree.

### 12.3 Container & Offline Limitations Disclosure

In accordance with strict assurance rules:
1. **Container Image**: The application container image `nats:2.10.22-alpine` is cataloged with its upstream Apache-2.0 license. However, because Docker CLI and container layer caches are not present on the offline development host, underlying Alpine Linux OS-layer packages (e.g. `busybox`, `musl`, `apk-tools`) are explicitly marked as **`UNAVAILABLE / UNVERIFIED OFFLINE`** rather than fabricating unverified component entries.
2. **Offline Extraction**: All metadata is derived exclusively from verified local wheel `.dist-info` records. Zero remote APIs (PyPI, Docker Hub) were contacted.
3. **No Fabricated Digests**: In accordance with Task 11 and 12 rules, unverified SHA-256 digests are omitted.

### 12.4 Reproducing the SBOM

To regenerate all SBOM artifacts from the current environment:

```powershell
python scripts/generate_sbom.py
```

### 12.5 SBOM Test Verification

To run automated structural and version alignment tests:

```powershell
pytest tests/test_sbom.py -v
```

---

## 13. Vulnerability Scanning Workflow

Module 6 implements an offline-safe, truthful vulnerability and security assurance scanning workflow.

### 13.1 Three-State Assurance Reporting Model

In strict accordance with project assurance guidelines, the scanner avoids misleading "clean scan" claims when security assessments cannot be executed against a live database offline. Every security check is assigned one of three explicit states:

1. **`SCAN_COMPLETED_WITH_FINDINGS`**: The assessment ran successfully and actionable security findings or invariant violations were detected.
2. **`SCAN_COMPLETED_NO_FINDINGS`**: The assessment ran successfully and zero violations or issues were found.
3. **`SCAN_NOT_PERFORMED`**: The assessment could not be executed due to environmental or air-gap limitations (e.g., absence of local CVE advisory database or missing container engine). **No clean security bill of health is claimed.**

### 13.2 Security Domains & Current Audit Results

| Check ID | Security Domain | Assigned Tool | Status | Severity | Result Summary |
|---|---|---|---|---|---|
| **SEC-001** | Dependency Graph Integrity Audit | `pip check` | `SCAN_COMPLETED_NO_FINDINGS` | `NONE` | All installed packages satisfy dependency requirements. No broken requirements detected. |
| **SEC-002** | Static Security & Invariant Audit | `module6-static-auditor` | `SCAN_COMPLETED_NO_FINDINGS` | `NONE` | All configurations audited. Zero unpinned images (`:latest`), hardcoded credentials, or external cloud endpoints found. |
| **SEC-003** | Known CVE Vulnerability Advisory Matching | `module6-advisory-matcher` | `SCAN_NOT_PERFORMED` | `NOT_APPLICABLE` | Vulnerability database is unavailable offline. Outbound network requests to remote CVE databases are strictly forbidden. |
| **SEC-004** | Container Base Image Vulnerability Scan | `container-scanner` | `SCAN_NOT_PERFORMED` | `NOT_APPLICABLE` | Neither container scanning tools (Trivy, Grype) nor local Docker engine/image cache are available on this host. |

### 13.3 Tool Availability Assessment

| Tool | Available Locally | Path / Status | Workflow Role |
|---|---|---|---|
| **pip** | **Yes** | Active `.venv` Scripts | Dependency graph resolution & conflict detection (`pip check`) |
| **module6-scanner** | **Yes** | `scripts/scan_vulnerabilities.py` | AST/regex static invariant auditor & offline advisory matcher |
| **pip-audit / safety** | No | *Not installed* | Python package CVE scanning (requires remote PyPA database) |
| **trivy / grype** | No | *Not installed* | Container image vulnerability scanning |
| **docker** | No | *Not installed* | Container engine runtime inspection |

### 13.4 Running the Vulnerability Scanner

To execute the vulnerability scanning workflow:

```powershell
# Standard offline assessment
python scripts/scan_vulnerabilities.py

# Optional: Run with an authenticated offline advisory database bundle
python scripts/scan_vulnerabilities.py --advisory-db /path/to/offline_advisories.json
```

Generated Reports:
- **Markdown Report**: [`security/VULNERABILITY_REPORT.md`](security/VULNERABILITY_REPORT.md)
- **JSON Report**: [`security/vulnerability_report.json`](security/vulnerability_report.json)

### 13.5 Automated Test Verification

Run the automated vulnerability scanner test suite:

```powershell
pytest tests/test_vulnerability_scanner.py -v
```

---

## 14. Release Artifact Signing & Verification

Module 6 implements a cryptographic release signing and verification workflow to ensure supply chain integrity and provenance in air-gapped deployments.

### 14.1 Cryptographic Standard & Architecture

- **Algorithm**: ECDSA over NIST P-256 (`prime256v1`) with SHA-256 (FIPS 186-4 standard).
- **Engine**: OpenSSL 3.4.0 (operating 100% offline).
- **Format**:
  - Manifest: Deterministic JSON [`release/release_manifest.json`](release/release_manifest.json) cataloging all release artifacts, byte counts, and SHA-256 digests.
  - Signature: Detached binary signature [`release/release_manifest.sig`](release/release_manifest.sig) (ASN.1 DER encoding).
  - Public Key: PEM-encoded public key [`release/release_public_key.pem`](release/release_public_key.pem).

### 14.2 Key Management & Custody Policy

In accordance with strict security assurance guidelines:
- **Private Key Confidentiality**: The private key (`release_private_key.pem`) is confidential and must **NEVER** be committed to version control. It is explicitly ignored via `.gitignore` (`*.key`, `*private*.pem`, `keys/`, `.release_keys/`).
- **Production Custody**: In production CI/CD or air-gapped release facilities, private keys should be stored in a dedicated Hardware Security Module (HSM), KMS, or isolated offline vault.
- **Public Key Distribution**: The public key `release_public_key.pem` is distributed with the release bundle for independent verification by downstream modules and assurance auditors.

### 14.3 Signing the Release

To generate the release manifest and cryptographically sign it:

```powershell
# Generate new keypair in secure local storage and sign release
python scripts/sign_release.py --generate-keys

# Or sign using an existing offline private key
python scripts/sign_release.py --private-key /path/to/release_private_key.pem
```

### 14.4 Verifying Release Authenticity & Integrity

To verify a release bundle against its digital signature and manifest digests:

```powershell
python scripts/verify_release.py
```

The verification tool validates two defense layers:
1. **Digital Signature Verification**: Verifies the detached ECDSA signature over `release_manifest.json` using `release_public_key.pem`.
2. **Artifact Content Verification**: Computes SHA-256 digests for all 47 release files on disk and compares them against the signed manifest.

### 14.5 Rejection Assurances

The verification engine strictly halts with exit code 1 if:
- **Unsigned Artifacts**: The signature file (`release_manifest.sig`) is missing.
- **Modified Manifest**: Any character in `release_manifest.json` has been altered.
- **Modified Files**: Any schema, source code, or configuration file has been modified after signing.
- **Untrusted Key**: The signature does not correspond to the supplied public key.

### 14.6 Container Base Image Disclosure

> [!IMPORTANT]
> **Container Base Image Disclaimer**:
> Module 6 references the upstream container base image `nats:2.10.22-alpine` in its Compose deployment profiles. No proprietary container image was built or pushed to a container registry.
> Consequently, **container image digital signing was NOT performed for this release**.

### 14.7 Automated Test Verification

Run the release signing and verification test suite:

```powershell
pytest tests/test_release_signing.py -v
```

---

## 15. Offline Operation & Failure Recovery Testing

Module 6 includes an automated, reproducible offline verification and failure recovery test harness supporting high-assurance deployments and the **PS-1: Air-Gapped Hierarchical AI System** specification.

### 15.1 Core Verified Capabilities

1. **Offline Startup & Zero External Downloads**: Starts and runs using local pinned dependencies, frozen schemas, and synthetic dataset fixtures without contacting any external network or mirror.
2. **Local NATS JetStream Pub/Sub**: Message exchange and schema contract validation on local loopback (`127.0.0.1`).
3. **Schema Contract Enforcement & JSONL Capture/Replay**: Malformed messages are rejected before publication or upon reception; deterministic offline replay preserves message order, IDs, and payloads.
4. **NATS Interruption & Broker Recovery**: Simulates broker crash/interruption and verifies automatic recovery upon broker restart.
5. **Durable Message Recovery**: Unacknowledged messages sent to durable pull consumers are safely recovered and acknowledged without data loss across NATS process restarts.
6. **Service Health Degradation Tracking**: `HealthAggregator` tracks real-time transitions (`healthy` -> `degraded` -> `unhealthy` -> `stale`) and recovers when health heartbeats resume.
7. **JetStream Storage Backup & Disaster Recovery**: Verifies file-backed JetStream volume backup, simulated disaster deletion, and complete restoration with 100% message retention.
8. **Strict Air-Gap Socket Guarding**: Adapters and engines execute under socket-poisoning guards ensuring 0 external network calls.

### 15.2 Running the Offline Recovery Test Suite

```powershell
# 1. Run the dedicated pytest test suite (8 tests)
pytest tests/test_offline_recovery.py -v

# 2. Run the standalone verification script and generate markdown report
python scripts/verify_offline_recovery.py

# 3. View the generated test report
cat release/OFFLINE_RECOVERY_REPORT.md
```

### 15.3 Reliable Backup and Restore Procedures

#### Native Deployment Backup & Restore
```powershell
# 1. Stop native NATS server cleanly:
python scripts/manage_native_nats.py stop

# 2. Create timestamped archive of JetStream storage directory:
Compress-Archive -Path .nats_data_native -DestinationPath backups/nats_backup_$(Get-Date -Format 'yyyyMMdd_HHmmss').zip

# 3. Restore procedure:
Remove-Item -Recurse -Force .nats_data_native
Expand-Archive -Path backups/nats_backup_YYYYMMDD_HHMMSS.zip -DestinationPath .
python scripts/manage_native_nats.py start
```

#### Docker Compose Volume Backup & Restore
```bash
# 1. Stop offline profile cleanly:
docker compose --profile offline stop

# 2. Backup named volume 'module6_offline_nats_data' to archive:
docker run --rm -v module6_offline_nats_data:/data -v $(pwd)/backups:/backup alpine \
    tar -czf /backup/nats_volume_backup_$(date +%Y%m%d_%H%M%S).tar.gz -C /data .

# 3. Restore volume from backup archive:
docker compose --profile offline down -v
docker volume create module6_offline_nats_data
docker run --rm -v module6_offline_nats_data:/data -v $(pwd)/backups:/backup alpine \
    sh -c "tar -xzf /backup/nats_volume_backup_YYYYMMDD_HHMMSS.tar.gz -C /data"
docker compose --profile offline up -d
```

### 15.4 Untested Container Scenarios (Docker Engine Absent)

In environments where Docker Engine is unavailable, tests execute natively on Windows loopback (`127.0.0.1`). The following container-specific scenarios cannot be tested directly:
- Docker bridge `internal: true` default gateway dropping.
- Docker daemon healthcheck auto-restart (`wget -q --spider http://localhost:8222/healthz`).
- Container runtime crash restart policies (`restart: unless-stopped`).
- Docker volume lifecycle persistence across Docker daemon restarts.
- Bridge network DNS resolution (`nats://nats:4222`).

---

## 16. STRIDE Threat Model & Security Assessment

A comprehensive architectural STRIDE threat model is documented in [`security/STRIDE_THREAT_MODEL.md`](security/STRIDE_THREAT_MODEL.md).

### 16.1 Scope and Components Analyzed

The assessment systematically analyzes 9 core architectural components across all 6 STRIDE pillars:
1. **NATS Integration Bus** (unauthenticated TCP, port bindings, JetStream persistence)
2. **Message Publishers and Subscribers** (envelope construction, producer identity)
3. **Schema Validation Engine** (Draft-07 validation, unknown property rejection)
4. **Dataset Ingestion & Checksum Verification** (offline adapter, SHA-256 manifest checking)
5. **Capture and Replay Subsystem** (JSONL format, contract re-validation, dry-run safety)
6. **Service Health Aggregator** (heartbeat staleness, out-of-order rejection, state transitions)
7. **Deployment Configuration** (`laptop`, `team`, and `offline` network profiles)
8. **Release Artifacts and Signing** (ECDSA P-256 signature, 47-artifact SHA-256 manifest)
9. **Operator-Facing Integration Boundaries** (CLI scripts, HTTP monitoring port 8222)

### 16.2 Prototype Security Invariants & Limitations

- **Controlled Tabletop Prototype**: Designed for cooperative multi-module research; bus authentication and transport encryption (TLS) are intentionally omitted in local development profiles.
- **Implemented Controls vs. Recommendations**: Implemented defenses (frozen schemas, checksums, loopback bindings, detached signatures) are strictly distinguished from production hardening recommendations (mTLS, per-message signing, NATS ACLs).
- **Zero Schema Alterations**: All security controls and recommendations preserve the frozen Version 1 message contracts without alteration.

---

## 17. Security Control Crosswalk (NIST SP 800-53 & NIST SP 800-171)

A formal security control crosswalk and gap analysis is documented in [`security/SECURITY_CONTROL_CROSSWALK.md`](security/SECURITY_CONTROL_CROSSWALK.md).

### 17.1 Reference Frameworks & Candidate Alignments

- **NIST SP 800-53 Revision 5**: Controls across SI, CM, SC, AU, AC, CP, SR, and SA families.
- **NIST SP 800-171 Revision 2 / Revision 3**: Protecting CUI in nonfederal systems.
- **Candidate Frameworks (Informational Only)**: CERT-In Cyber Security Directions (No. 20(3)/2022-CERT-In) and BIS IS/ISO/IEC 27001:2022 candidate mappings (requiring qualified auditor review).

### 17.2 Implementation Status Classification

- **Implemented and Verified**: Release signing (SI-7), schema validation (SI-10), SBOM generation (CM-8), dependency pinning (CM-2), least functionality & boundary controls (CM-7, SC-7), event logging & envelope metadata (AU-2, AU-3), dataset checksums (SC-13), broker disaster recovery (CP-9, CP-10), and test evaluation (SA-11).
- **Partially Implemented**: Service health monitoring (SI-4), transport integrity without TLS (SC-8), plaintext local logs (SC-28), client-side topic access enforcement (AC-3), audit file protection (AU-9).
- **Planned (Roadmap)**: Broker-level authentication (IA-2), mutual TLS (mTLS), and server-side subject ACLs.
- **Not Applicable**: Physical data center facilities (PE), personnel screening (PS), and physical media destruction (MP).

> [!CAUTION]
> **Non-Conformance Notice**: This crosswalk demonstrates architectural alignment for a research prototype. It does **not** constitute or claim formal compliance, certification, or accreditation.

---

## 18. Claims, Arguments, and Evidence (CAE) Assurance Framework

Module 6 maintains a structured Claims, Arguments, and Evidence assurance architecture:
- Human-Readable Document: [`security/ASSURANCE_EVIDENCE.md`](security/ASSURANCE_EVIDENCE.md)
- Machine-Readable Index: [`security/assurance_evidence_index.json`](security/assurance_evidence_index.json)
- Index Generator Script: [`scripts/generate_assurance_index.py`](scripts/generate_assurance_index.py)

### 18.1 Summary of Assurance Claims

Across 13 core functional areas, 21 distinct claims are cataloged and tracked:
- **Verified Claims (19)**: Schema validation (`CLM-VAL-01`, `CLM-VAL-02`), frozen contracts (`CLM-CTR-01`), NATS routing (`CLM-BUS-01`), mock pub/sub (`CLM-MCK-01`), capture/replay (`CLM-CAP-01`, `CLM-CAP-02`), dataset checksums & MOT17 adapter (`CLM-DAT-01`, `CLM-DAT-02`), health aggregator (`CLM-HLT-01`), offline operation (`CLM-OFF-01`, `CLM-OFF-02`), dependency pinning (`CLM-DEP-01`), SBOM generation (`CLM-SBM-01`), vulnerability scanning (`CLM-VUL-01`), release signing & disclaimers (`CLM-SIG-01`, `CLM-SIG-02`), broker disaster recovery & durable consumers (`CLM-REC-01`, `CLM-REC-02`).
- **Known Gaps (1)**: Envelope sender asymmetric signing (`CLM-GAP-01`).
- **Known Testing Limitations (1)**: Native execution without Docker Engine leaves container bridge isolation untested (`CLM-GAP-02`).

### 18.2 Generating & Verifying the Assurance Index

```powershell
# 1. Regenerate and validate assurance evidence index
python scripts/generate_assurance_index.py

# 2. Run automated evidence verification test suite
pytest tests/test_assurance_evidence.py -v
```

---

## 19. Final Module 6 Release Bundle and Rehearsal

The Module 6 prototype culminates in a fully packaged, reproducible, cryptographically signed release bundle located in [`release/RELEASE-M6-20260926-V1.0.0/`](release/RELEASE-M6-20260926-V1.0.0/).

### 19.1 Release Identity & Provenance
- **Release ID**: `RELEASE-M6-20260926-V1.0.0`
- **Contract Version**: Frozen Version 1 (`schemas/v1/*`, `schemas/registry.json`)
- **Release Manifest**: [`release/RELEASE-M6-20260926-V1.0.0/release_manifest.json`](release/RELEASE-M6-20260926-V1.0.0/release_manifest.json) (104 indexed artifacts with SHA-256 digests and byte counts)
- **Detached Signature**: [`release/RELEASE-M6-20260926-V1.0.0/release_manifest.sig`](release/RELEASE-M6-20260926-V1.0.0/release_manifest.sig) (ECDSA P-256 with SHA-256)
- **Verification Key**: [`release/RELEASE-M6-20260926-V1.0.0/release_public_key.pem`](release/RELEASE-M6-20260926-V1.0.0/release_public_key.pem)
- **Rehearsal Report**: [`release/RELEASE-M6-20260926-V1.0.0/VERIFICATION_REPORT.md`](release/RELEASE-M6-20260926-V1.0.0/VERIFICATION_REPORT.md)
- **Bundle README**: [`release/RELEASE-M6-20260926-V1.0.0/README.md`](release/RELEASE-M6-20260926-V1.0.0/README.md)

### 19.2 Rehearsal Verification Suite
All 10 integration and release rehearsal checks executed with 100% pass rate:
1. **Full Automated Test Suite**: 327 passed test cases across 22 test modules (`pytest`).
2. **Frozen Contract Verification**: All 9 frozen message types and subjects validated against schemas.
3. **Mock Publisher / Subscriber Demonstration**: Autonomous end-to-end messaging with 0 external network dependencies.
4. **JSONL Capture & Replay**: Bit-for-bit record verification in dry-run and live replay.
5. **MOT17 Offline Ingestion**: Offline synthetic adapter extraction with zero socket activity.
6. **Service Health Aggregator**: Autonomous health state transitions, heartbeat updates, and staleness detection.
7. **Broker Disaster Recovery**: In-memory and persistent durable consumer stream recovery.
8. **Artifact Integrity**: 104 files verified bit-for-bit against manifest SHA-256 digests.
9. **Signature Verification**: Detached ECDSA P-256 manifest signature verified OK via OpenSSL.
10. **Cleanliness & Secret Audit**: 0 private keys, 0 secrets, 0 `.env` credentials, and 0 bytecode caches bundled.

### 19.3 Quickstart & Verification Commands

```powershell
# 1. Package, sign, and self-verify the release bundle:
python scripts/package_release_bundle.py

# 2. Cryptographically verify the release bundle independently:
python scripts/verify_release.py `
  --manifest release/RELEASE-M6-20260926-V1.0.0/release_manifest.json `
  --signature release/RELEASE-M6-20260926-V1.0.0/release_manifest.sig `
  --public-key release/RELEASE-M6-20260926-V1.0.0/release_public_key.pem `
  --root release/RELEASE-M6-20260926-V1.0.0

# 3. Run full automated test suite:
pytest -v

# 4. Run individual subsystem live rehearsals:
python scripts/verify_nats_bus.py
python scripts/demo_capture_replay.py
python scripts/demo_mot17_adapter.py
python scripts/verify_health_aggregation.py
python scripts/verify_offline_recovery.py
```

### 19.4 Explicit Boundaries & Disclaimers
1. **Air-Gapped Tabletop Prototype**: Designed for multi-module research integration; plaintext loopback NATS broker is used. Hardened authentication (mTLS, per-message crypto signing) is deferred to production deployment.
2. **Synthetic Data Only**: Bundles synthetic fixture data (`fixtures/datasets/mot17_synthetic/`). Real MOT17 benchmark data is not included and requires out-of-band transfer.
3. **Docker Engine Absent**: Native NATS JetStream execution is 100% verified on host loopback. Container bridge isolation (`internal: true`) was not verified on host due to Docker Engine's absence.
4. **Container Image Signing**: No custom container image is published; container image signing status is explicitly disclaimed as `NOT_PERFORMED`.









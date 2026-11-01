# Module 2 to Module 6 NATS Integration Report

**Document ID:** `MODULE_2_INTEGRATION_REPORT.md`  
**Component:** Module 6 Integration Bus, Deployment and Assurance  
**Integration Target:** Module 2 (Unit AI and Local Event Production)  
**Author:** Senior Python Integration Engineer  
**Date:** 2026-09-28  
**Contract Version:** 1.0.0 (Frozen)  
**Status:** IMPLEMENTED, TESTED & LIVE NATS VERIFIED  

---

## 1. Executive Summary

This integration connects **Module 2 (Unit AI / Local Event Production)** to **Module 6's NATS JetStream Integration Bus**. Module 2 consumes upstream optical frames (`SourceFrame` on `hev.v1.source.frame`), processes them using its real YOLOv8n object detector and restart-safe IOU tracker, evaluates local region-of-interest (ROI) rules, and publishes structured, contract-validated observations (`UnitEvent` on `hev.v1.unit.event`) back to the bus. It also reports operational telemetry and service health (`ServiceHealth` on `hev.v1.service.health`) to Module 6's health aggregator.

To preserve the implementation integrity of Module 2 and prevent code regressions, a high-performance, non-invasive integration adapter was created inside Module 6:

- **Adapter Location:** [`Module-6/src/module6/adapters/module2_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/module2_adapter.py)
- **Adapter Class:** `Module2Adapter`
- **Configuration Class:** `Module2AdapterConfig`
- **CLI Runner:** [`Module-6/scripts/run_module2_adapter.py`](file:///e:/IBM%20project/Module-6/scripts/run_module2_adapter.py)
- **Live Verification Script:** [`Module-6/scripts/verify_module2_live_nats.py`](file:///e:/IBM%20project/Module-6/scripts/verify_module2_live_nats.py)
- **Dedicated Test Suite:** [`Module-6/tests/test_module2_adapter.py`](file:///e:/IBM%20project/Module-6/tests/test_module2_adapter.py) (16/16 tests pass)
- **Regression Status:** 357/357 Module 6 tests passing (341 baseline + 16 new adapter tests)
- **Module 2 Suite:** 14/14 tests passing
- **Module 1 Suite:** 14/14 adapter tests passing

---

## 2. Integration Architecture

The adapter operates as an asynchronous, event-driven service bridging NATS JetStream stream `HEV_EVENTS` to Module 2's AI inference engine:

```
+-----------------------------------------------------------------------------------------+
|                                    NATS JETSTREAM BUS                                   |
|                                    (stream: HEV_EVENTS)                                 |
|                                                                                         |
|   Subject: hev.v1.source.frame  ───┐                                                    |
|                                     │                                                   |
|   Subject: hev.v1.unit.event    ◄───┼───────────────────────────────────────────────┐   |
|                                     │                                               │   |
|   Subject: hev.v1.service.health◄───┼───────────────────────────────────────────┐   │   |
+-------------------------------------│-------------------------------------------│---│---+
                                      │                                           │   │
                                      ▼ (Durable Consumer Subscription)           │   │
+---------------------------------------------------------------------------------│---│---+
|                       MODULE 6: MODULE 2 INTEGRATION ADAPTER                    │   │
|                      (src/module6/adapters/module2_adapter.py)                  │   │
|                                                                                 │   │
|  [Durable JetStream Consumer]  Subscribes with explicit manual acknowledgement  │   │
|                                │                                                │   │
|  [Validation & Unpack Gate]    Validates CommonMessageEnvelope & SourceFrame    │   │
|                                │                                                │   │
|  [Deduplication Gate]          Suppresses duplicate frames using LRU cache and  │   │
|                                persistent JSON checkpoint                       │   │
|                                │                                                │   │
|  [Security Gate]               Rejects unauthorized or revoked frame sources;   │   │
|                                optionally verifies SHA-256 frame checksum       │   │
|                                │                                                │   │
|  [Frame Path Resolver]         Resolves frame_ref to local filesystem           │   │
|                                │                                                │   │
|  [Image Loader & CV2]          Reads frame into BGR NumPy array                 │   │
|                                │                                                │   │
|  ==============================│==============================================  │   │
|  |             MODULE 2 REAL AI INFERENCE PIPELINE                           |  │   │
|  |                                                                           |  │   │
|  |  [UnitDetector (YOLOv8n)]   Inference with weights SHA-256 verification   |  │   │
|  |                             (Approved vocabulary: bottle, bag, chair, box)|  │   │
|  |                             Calculates empirical inference latency        |  │   │
|  |                                    │                                      |  │   │
|  |  [IOUTracker]               Assigns stable, restart-safe track IDs        |  │   │
|  |                             Namespaced by camera source and restart count |  │   │
|  |                                    │                                      |  │   │
|  |  [LocalRuleEngine]          Evaluates configured ROI intrusion & dwell    |  │   │
|  |                             (Produces empirical local_condition tag)      |  │   │
|  =====================================│=======================================  │   │
|                                       ▼                                         │   │
|  [Envelope Builder]            Wraps detections into frozen CommonMessageEnvelope;  │   │
|                                preserves parent_frame_id, causation_id,         │   │
|                                correlation_id, and model metadata               │   │
|                                       │                                         │   │
|  [Draft 2020-12 Validator]     Strict validation against v1/unit_event.json     │   │
|                                       │                                         │   │
|  [JetStream Publisher]         Publishes validated UnitEvent envelopes ─────────┼───┘
|                                       │                                         │
|  [Health Heartbeat Engine]     Emits ServiceHealth status to aggregator ────────┘
|                                       │
|  [Explicit Ack Gate]           Calls raw_msg.ack() ONLY after successful
|                                publication of all resulting UnitEvents
+-----------------------------------------------------------------------------------------+
```

---

## 3. Files Created and Modified

| File | Action | Purpose |
|---|---|---|
| [`Module-6/src/module6/adapters/module2_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/module2_adapter.py) | **Created** | Core integration adapter containing JetStream consumer, deduplication gate, real YOLOv8 pipeline execution, schema validation, envelope wrapping, manual acknowledgement, and health heartbeat reporting. |
| [`Module-6/src/module6/adapters/__init__.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/__init__.py) | **Modified** | Updated module exports to expose `Module2Adapter`, `Module2AdapterConfig`, and `AdapterTelemetry`. |
| [`Module-6/scripts/run_module2_adapter.py`](file:///e:/IBM%20project/Module-6/scripts/run_module2_adapter.py) | **Created** | Production CLI runner supporting continuous push consumption (`--continuous`) and single-batch processing (`--once`). |
| [`Module-6/scripts/verify_module2_live_nats.py`](file:///e:/IBM%20project/Module-6/scripts/verify_module2_live_nats.py) | **Created** | Automated end-to-end live verification script testing real SourceFrame publish, live inference, UnitEvent receipt, and strict schema validation. |
| [`Module-6/tests/test_module2_adapter.py`](file:///e:/IBM%20project/Module-6/tests/test_module2_adapter.py) | **Created** | 16 dedicated unit and integration tests verifying all adapter behaviors. |
| [`Module-6/MODULE_2_INTEGRATION_REPORT.md`](file:///e:/IBM%20project/Module-6/MODULE_2_INTEGRATION_REPORT.md) | **Created** | This comprehensive technical audit and integration report. |

> **Non-Invasive Verification:**  
> Zero files in `Module 1/`, `Module 2/`, `Module-3/`, or `Module-6/schemas/` were modified. The release manifest signature (`release/release_manifest.json`) remains completely untouched.

---

## 4. Message Mapping and Transformations

### 4.1 Inbound SourceFrame Reception (`hev.v1.source.frame`)
The adapter unpacks `SourceFrame` messages delivered over JetStream. Both full `CommonMessageEnvelope` dictionaries and direct payload dictionaries are supported:

| Inbound Field (`SourceFrame`) | Adapter Processing | Rationale |
|---|---|---|
| `event_id` | Deduplication check against in-memory LRU set and persisted checkpoint; used as `parent_frame_id` and `causation_id` in downstream `UnitEvent`s. | Identity and lineage preservation. |
| `source_id` | Selects or instantiates dedicated camera `IOUTracker` and `LocalRuleEngine` instances. | Prevents track ID collisions across camera sources. |
| `frame_ref` | Resolved to local disk path via `resolve_frame_path` (checks Module 2, Module 1, and workspace root paths). | Cross-module path portability. |
| `sequence` | Passed to tracker and rule engine for temporal evaluation. | Frame ordering. |
| `checksum` | If `verify_checksums=True`, compared against `sha256_of_file(frame_path)`. | Cryptographic tamper detection. |
| `authorization_status` | Security Gate: If not `"authorized"`, processing is halted, telemetry recorded, and message acknowledged. | Security boundary enforcement. |
| `correlation_id` | Preserved from inbound envelope (or defaults to `event_id`) and forwarded to `UnitEvent` envelope. | Operational tracing across modules. |

### 4.2 Outbound UnitEvent Mapping (`hev.v1.unit.event`)
Module 2's AI detection outputs map directly and unambiguously to the frozen `v1/unit_event.json` contract:

| Target Schema Field (`v1/unit_event.json`) | Source Expression | Type | Constraints / Verification |
|---|---|---|---|
| `event_id` | `str(uuid.uuid4())` | `string` | Unique UUIDv4 per detection. |
| `parent_frame_id` | `source_frame["event_id"]` | `string` | Preserved exactly from parent frame. |
| `model_id` | `detector.model_id` | `string` | e.g. `"yolov8n:0.35:cpu"`. |
| `model_hash` | `detector.model_hash` | `string` | `sha256:<64 hex>` of weights file. |
| `class` | `det.class_name` | `string` | Filtered to approved vocabulary (`bottle`, `bag`, `chair`, `box`, `lab_equipment`). |
| `track_id` | `track_id` | `string` | Restart-safe identifier (e.g. `cam-tabletop-photo-r18-a9ec6115`). |
| `confidence` | `round(float(det.confidence), 4)` | `number` | Float in range `[0.0, 1.0]`. |
| `region` | `{"x": det.x, "y": det.y, "width": det.width, "height": det.height}` | `object` | Normalized coordinates `[0.0, 1.0]`. |
| `observed_at` | `now_iso()` | `string (date-time)` | ISO 8601 UTC timestamp ending in `Z`. |
| `local_condition` | `rule_engine.evaluate(...)` | `string (optional)` | Optional empirical anomaly tag (e.g. `"restricted_zone_entry:restricted_area"`). |

### 4.3 Envelope Wrapping (`v1/envelope.json`)
Every outgoing `UnitEvent` is wrapped using `build_envelope`:
- `message_id`: Fresh UUIDv4
- `message_type`: `"UnitEvent"`
- `schema_version`: `"1.0.0"`
- `run_id`: Configured operational run ID (e.g. `run-m2-...`)
- `producer`: `"Module 2"` (matching `schemas/registry.json`)
- `produced_at`: ISO 8601 UTC timestamp
- `correlation_id`: Preserved from inbound `SourceFrame` envelope
- `causation_id`: Set directly to `parent_frame_id` (the triggering `SourceFrame`'s `event_id`)

### 4.4 ServiceHealth Mapping (`hev.v1.service.health`)
The adapter emits periodic or on-demand health reports satisfying `v1/service_health.json`:
- `event_id`: Fresh UUIDv4
- `service_id`: `"module2-unit-ai"`
- `state`: `"healthy"`, `"degraded"`, `"starting"`, or `"stopped"`
- `version`: `"1.0.0"`
- `checked_at`: ISO 8601 UTC timestamp
- `details`: Structured telemetry containing model ID, model hash, device, confidence threshold, active sources, processed frames, published events, latency percentiles (`latency_p50_ms`, `latency_p95_ms`), throughput FPS, and uptime.

---

## 5. Processing and Delivery Reliability

1. **Explicit Manual Acknowledgement (`manual_ack=True`):**  
   The consumer never auto-acknowledges incoming `SourceFrame` messages. Acknowledgement (`await raw_msg.ack()`) occurs **only after** all resulting `UnitEvent` envelopes are validated and confirmed published by NATS JetStream.
2. **Durable JetStream Consumer:**  
   The adapter binds to a durable consumer (`module2_unit_ai_processor`). On restarts, the consumer resumes from the last acknowledged message offset.
3. **Idempotent Deduplication Protection:**  
   The adapter maintains a bounded in-memory LRU set (default 10,000 entries) and persists processed `event_id`s in `module2_adapter_checkpoint.json`. If a redelivered `SourceFrame` has already been processed, it is immediately acknowledged and skipped without duplicate AI inference or event re-emission.
4. **Poison-Pill Protection:**  
   If a message is corrupt (cannot be decoded from JSON or fails fundamental schema requirements), the adapter logs a warning, records `malformed_messages` in telemetry, and acknowledges the message to prevent infinite retry starvation.
5. **Transient Failure Redelivery:**  
   If a transient error occurs during NATS publishing (e.g. connection glitch), the message is NOT acknowledged; the adapter issues a `nak()` with delay or lets JetStream redeliver according to the stream's retry policy.
6. **Graceful Shutdown:**  
   On `SIGINT`/`SIGTERM` or calling `adapter.close()`, the adapter drains in-flight inferences, publishes a final `stopped` `ServiceHealth` message, saves the deduplication checkpoint to disk, and closes the NATS client connection cleanly.

---

## 6. Adapter Configuration

The adapter supports constructor parameters, CLI flags, and environment variables:

| Parameter | Environment Variable | Default Value | Description |
|---|---|---|---|
| `nats_url` | `MODULE6_NATS_URL` or `NATS_URL` | `nats://127.0.0.1:4222` | NATS JetStream server connection URL. |
| `stream_name` | `MODULE6_STREAM_NAME` | `HEV_EVENTS` | Authoritative NATS JetStream stream name. |
| `input_subject` | `MODULE2_INPUT_SUBJECT` | `hev.v1.source.frame` | Inbound subject for SourceFrame messages. |
| `output_subject` | `MODULE2_OUTPUT_SUBJECT` | `hev.v1.unit.event` | Outbound subject for UnitEvent messages. |
| `health_subject` | `MODULE2_HEALTH_SUBJECT` | `hev.v1.service.health` | Outbound subject for ServiceHealth messages. |
| `consumer_name` | `MODULE2_CONSUMER_NAME` | `module2_unit_ai_processor` | JetStream durable consumer name. |
| `weights_path` | `MODULE2_WEIGHTS_PATH` | `<root>/Module 2/yolov8n.pt` | Path to YOLOv8n weights binary. |
| `conf_threshold` | `MODULE2_CONF_THRESHOLD` | `0.35` | Object detection confidence threshold. |
| `device` | `MODULE2_DEVICE` | `cpu` | Compute device (`cpu` or `cuda`). |
| `service_id` | `MODULE2_SERVICE_ID` | `module2-unit-ai` | Service identifier for health reporting. |
| `run_id` | `MODULE2_RUN_ID` | `run-m2-<timestamp>` | Execution run ID populated in envelopes. |
| `checkpoint_path`| `MODULE2_CHECKPOINT_PATH` | `<root>/Module-6/data/checkpoints/module2_adapter_checkpoint.json` | Persistent JSON checkpoint file. |
| `health_interval`| N/A | `10.0` | Heartbeat publication interval in seconds. |
| `verify_checksums`| `MODULE2_VERIFY_CHECKSUMS` | `False` | Validate SHA-256 frame checksums before inference. |
| `roi_zone` | `MODULE2_ROI_ZONE` | `None` | Restricted zone coords (`"xmin,ymin,xmax,ymax"`). |
| `log_level` | `MODULE2_LOG_LEVEL` | `"INFO"` | Standard Python logging level. |

---

## 7. Test Results

### 7.1 Dedicated Module 2 Adapter Test Suite
Command: `.venv\Scripts\pytest.exe Module-6\tests\test_module2_adapter.py -v`

| Test Case | Scenario Verified | Result |
|---|---|---|
| `test_process_source_frame_valid_inference_and_unit_event_generation` | Real YOLOv8 inference executes, tracks assigned, envelopes strictly validate against frozen schemas. | **PASSED** |
| `test_security_rejection_of_unauthorized_source_frame` | Unauthorized frames rejected by security gate without running AI inference. | **PASSED** |
| `test_security_rejection_of_revoked_source_frame` | Revoked camera frames rejected by security gate. | **PASSED** |
| `test_checksum_verification_failure_rejects_corrupted_frame` | Checksum tampering detected and rejected when checksum verification enabled. | **PASSED** |
| `test_missing_frame_file_handled_gracefully` | Missing image files logged to telemetry without unhandled exceptions or crashes. | **PASSED** |
| `test_duplicate_source_frame_suppression` | Duplicate event IDs suppressed by LRU cache; second pass produces 0 events. | **PASSED** |
| `test_checkpoint_persistence_and_restart_recovery` | Checkpoint written to disk; new adapter instance restores known event IDs on restart. | **PASSED** |
| `test_roi_zone_local_condition_evaluated_and_preserved` | ROI rule engine triggers `local_condition` tag while preserving empirical detections. | **PASSED** |
| `test_malformed_source_frame_handled_safely` | Malformed messages without event ID safely logged to telemetry without crashing. | **PASSED** |
| `test_nats_publication_with_mock_bus` | Inbound frames produce validated UnitEvents published to `hev.v1.unit.event`. | **PASSED** |
| `test_publish_failure_records_error_and_does_not_ack` | Temporary publish failures do NOT acknowledge message; NAK called for redelivery. | **PASSED** |
| `test_contract_validation_error_acks_poison_pill` | Contract validation errors (poison pills) acknowledged to avoid blocking stream. | **PASSED** |
| `test_service_health_publication_and_schema_validation` | `publish_health()` emits valid `ServiceHealth` envelope with full telemetry. | **PASSED** |
| `test_service_health_consumed_by_module6_health_aggregator` | `HealthAggregator.process_message()` accepts and tracks Module 2 health state. | **PASSED** |
| `test_lifecycle_heartbeat_and_graceful_shutdown` | Heartbeat background task executes and clean shutdown finishes without leaks. | **PASSED** |
| `test_live_nats_end_to_end_source_frame_to_unit_event` | Full live JetStream publish -> consume -> AI -> publish UnitEvent verified. | **PASSED** |

**Summary: 16 passed in 6.44s (100% green).**

### 7.2 Full Module 6 Regression Suite
Command: `.venv\Scripts\pytest.exe Module-6\tests -v`
- Baseline tests: 341
- Module 2 Adapter tests: 16
- Total tests executed: **357**
- Passed: **357 (100%)**
- Failed: **0**
- Execution time: 16.29s

### 7.3 Module 2 Component Test Suite
Command: `.venv\Scripts\pytest.exe "Module 2/tests" -v`
- Tests executed: **14**
- Passed: **14 (100%)**
- Execution time: 5.02s

---

## 8. Live NATS Verification Results

Verification was performed against a live native NATS server (`nats-server.exe` v2.15.0) with JetStream enabled on `127.0.0.1:4222`:

```
=================================================================
MODULE 6: LIVE NATS END-TO-END VERIFICATION (MODULE 2 ADAPTER)
=================================================================
[1] Connecting subscriber client to NATS JetStream (nats://127.0.0.1:4222)...
[+] Subscriptions established on 'hev.v1.unit.event' and 'hev.v1.service.health'.
[2] Initializing Module 2 Adapter with real YOLOv8n detector...
[+] Adapter push consumer active (Model ID: yolov8n:0.35:cpu, Hash: sha256:f59b3d833e2ff...)
[3] Publishing real SourceFrame to 'hev.v1.source.frame'...
[+] Published SourceFrame: 8f66eed3-7216-49a2-bd0f-08c96c6c5ba5 (ref: 000000.jpg)
[4] Waiting for AI inference and JetStream publication to 'hev.v1.unit.event'...
    Delivered to hev.v1.unit.event: 5 messages
[5] Validating all received UnitEvent envelopes against frozen JSON Schemas...
[+] All 5 received UnitEvent envelopes PASSED strict schema validation (0 errors)!
[6] Testing ServiceHealth publication and schema validation...
    Delivered to hev.v1.service.health: 1 messages
[+] Received ServiceHealth envelope PASSED schema validation!
-----------------------------------------------------------------
SAMPLE DELIVERED UNIT EVENT:
  Envelope Message ID : 2d7cb688-829c-4544-87c4-06e9e8af6ea4
  Producer            : Module 2
  Parent Frame ID     : 8f66eed3-7216-49a2-bd0f-08c96c6c5ba5
  Detected Class      : bottle
  Track ID            : cam-tabletop-photo-r18-a9ec6115
  Confidence          : 0.8949
  Region              : {'x': 0.1685, 'y': 0.4754, 'width': 0.1203, 'height': 0.3756}
  Model ID            : yolov8n:0.35:cpu
  Model Hash          : sha256:f59b3d833e2ff32e1...
-----------------------------------------------------------------
SAMPLE DELIVERED SERVICE HEALTH:
  Service ID          : module2-unit-ai
  State               : healthy
  Model ID            : yolov8n:0.35:cpu
  Processed Frames    : 1
  Published Events    : 5
  Latency p50 / p95   : 1510.56ms / 1510.56ms
-----------------------------------------------------------------
[+] LIVE NATS INTEGRATION VERIFIED WITH 100% SUCCESS.
```

---

## 9. Known Limitations & Operational Considerations

1. **Inference Latency Profile:**  
   On standard laptop CPU baselines, YOLOv8n inference executes in approximately 150ms – 1500ms per frame depending on CPU load. In single-worker push mode, consumption throughput is bounded by CPU inference capacity. For higher frame rates (e.g. >10 FPS), GPU acceleration (`--device cuda`) or multiple parallel consumer workers with JetStream queue groups can be utilized.
2. **Frame Storage Access:**  
   `SourceFrame` messages deliver a `frame_ref` (file path or URI). The adapter resolves these references locally against the workspace file structure. In distributed multi-node deployments, `frame_ref` should point to a shared network mount (e.g. NFS / SMB) or object store URI.
3. **Deduplication Cache Size:**  
   The in-memory LRU deduplication cache defaults to 10,000 entries. Persistent checkpointing writes periodically and on shutdown to preserve state across service restarts.

---

## 10. Operator Instructions: Starting the Integrated Pipeline

### Step 1: Start Local Native NATS Server
```powershell
python Module-6/scripts/manage_native_nats.py start
```
Check status:
```powershell
python Module-6/scripts/manage_native_nats.py status
```

### Step 2: Start Module 1 Integration Adapter (Continuous Polling)
```powershell
python Module-6/scripts/run_module1_adapter.py --continuous --poll-interval 1.0
```

### Step 3: Start Module 2 Integration Adapter (Continuous Consumer)
```powershell
python Module-6/scripts/run_module2_adapter.py --continuous
```

### Step 4: Run Live End-to-End Verification
```powershell
python Module-6/scripts/verify_module2_live_nats.py
```

### Step 5: Stop the NATS Server (When Complete)
```powershell
python Module-6/scripts/manage_native_nats.py stop
```

---

## 11. Conclusion

Module 2 (Unit AI / Local Event Production) is now completely integrated with Module 6's NATS JetStream integration bus. The integration preserves 100% of Module 2's real AI capabilities (YOLOv8n detector, IOUTracker, LocalRuleEngine), enforces frozen v1 message contracts, provides robust delivery guarantees with manual JetStream acknowledgements, and reports continuous health telemetry to Module 6's HealthAggregator.

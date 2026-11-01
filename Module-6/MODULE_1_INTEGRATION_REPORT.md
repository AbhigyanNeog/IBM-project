# Module 1 to Module 6 NATS Integration Report

**Document ID:** `MODULE_1_INTEGRATION_REPORT.md`  
**Component:** Module 6 Integration Bus, Deployment and Assurance  
**Integration Target:** Module 1 (Data Acquisition and Trusted Ingestion)  
**Author:** Senior Python Integration Engineer  
**Date:** 2026-09-28  
**Contract Version:** 1.0.0 (Frozen)  
**Status:** IMPLEMENTED, TESTED & LIVE NATS VERIFIED  

---

## 1. Executive Summary

This integration links **Module 1 (Trusted Ingestion)** with **Module 6's NATS JetStream Integration Bus**. Module 1's authoritative outputs are file-based JSON Lines (`events.jsonl` and `source_health.jsonl`). To preserve Module 1's implementation integrity without modifying any upstream code, a high-performance, non-invasive integration adapter was created inside Module 6:

- **Location:** [`Module-6/src/module6/adapters/module1_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/module1_adapter.py)
- **Adapter Class:** `Module1Adapter`
- **CLI Runner:** [`Module-6/scripts/run_module1_adapter.py`](file:///e:/IBM%20project/Module-6/scripts/run_module1_adapter.py)
- **Live Verification Script:** [`Module-6/scripts/verify_module1_live_nats.py`](file:///e:/IBM%20project/Module-6/scripts/verify_module1_live_nats.py)
- **Test Suite:** [`Module-6/tests/test_module1_adapter.py`](file:///e:/IBM%20project/Module-6/tests/test_module1_adapter.py) (14/14 tests pass)
- **Regression Status:** 341/341 Module 6 tests passing (327 baseline + 14 adapter tests)

---

## 2. Integration Architecture

The adapter operates as an asynchronous, non-invasive bridge that tails Module 1's append-only JSONL files, validates each record against Module 6's authoritative JSON Schemas, wraps payloads in standard Common Message Envelopes, and publishes them to NATS JetStream under the frozen v1 topic namespace.

```
+---------------------------------------------------------------------------------+
|                                MODULE 1 PIPELINE                                |
|                                                                                 |
|  [Optical / Camera Feed] ──> [FastAPI / Replay] ──> SHA-256 Checksum & Dedup    |
|                                                          │                      |
|                                                          ▼                      |
|                                 +----------------------------------+            |
|                                 | File-Based JSONL Output          |            |
|                                 | - data/events.jsonl              |            |
|                                 | - data/source_health.jsonl       |            |
|                                 +----------------------------------+            |
+--------------------------------------------------│------------------------------+
                                                   │ (Read-Only Binary Tail)
                                                   ▼
+---------------------------------------------------------------------------------+
|                     MODULE 6: MODULE 1 INTEGRATION ADAPTER                      |
|                    (src/module6/adapters/module1_adapter.py)                     |
|                                                                                 |
|  [Safe File Reader]     Reads complete newline-terminated records; safely       |
|                         holds in-flight partial lines until complete.           |
|                                │                                                |
|  [Record Identifier]    Identifies SourceFrame vs. SourceHealth signatures.     |
|                                │                                                |
|  [Schema Transformer]   Unambiguous conversion: reason: null -> reason: "".     |
|                                │                                                |
|  [Deduplication Gate]   Checks in-memory & persisted LRU event_id cache.        |
|                                │                                                |
|  [Envelope Builder]     Wraps payload into CommonMessageEnvelope; preserves     |
|                         correlation_id & causation_id (event_id).               |
|                                │                                                |
|  [Validation Engine]    Strict Draft 2020-12 validation via validate_message(). |
|                                │                                                |
|  [Atomic Checkpoint]    Updates byte offset & processed event IDs on disk.      |
+--------------------------------│------------------------------------------------+
                                 │
                   JetStream Publish (NatsBus)
                                 ▼
+---------------------------------------------------------------------------------+
|                    NATS JETSTREAM BUS (stream: HEV_EVENTS)                      |
|                                                                                 |
|   Subject: hev.v1.source.frame   ──> Consumed by Module 2 (Unit AI), Module 6   |
|   Subject: hev.v1.source.health  ──> Consumed by Module 3 (Fusion), Module 6    |
+---------------------------------------------------------------------------------+
```

---

## 3. Files Created

| File | Purpose |
|---|---|
| [`Module-6/src/module6/adapters/__init__.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/__init__.py) | Package initialization exposing `Module1Adapter`, `Module1AdapterConfig`, `AdapterSyncSummary`, and `AdapterFileStats`. |
| [`Module-6/src/module6/adapters/module1_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/module1_adapter.py) | Core integration adapter containing record identification, safe file reading, schema transformations, deduplication, atomic checkpointing, and NATS JetStream publication. |
| [`Module-6/scripts/run_module1_adapter.py`](file:///e:/IBM%20project/Module-6/scripts/run_module1_adapter.py) | Command-line runner supporting both single-pass sync (`--once`) and background continuous polling (`--continuous`). |
| [`Module-6/scripts/verify_module1_live_nats.py`](file:///e:/IBM%20project/Module-6/scripts/verify_module1_live_nats.py) | End-to-end automated verification script testing real file ingestion, JetStream publication, subscriber delivery, and full schema validation. |
| [`Module-6/tests/test_module1_adapter.py`](file:///e:/IBM%20project/Module-6/tests/test_module1_adapter.py) | 14 dedicated unit and integration tests verifying all adapter behaviors. |
| [`Module-6/MODULE_1_INTEGRATION_REPORT.md`](file:///e:/IBM%20project/Module-6/MODULE_1_INTEGRATION_REPORT.md) | This comprehensive technical audit and integration report. |

> **Contract & Release Integrity Note:**  
> Zero files in `Module 1/`, `Module 2/`, `Module-3/`, or `Module-6/schemas/` were modified. The release manifest signature (`release/release_manifest.json`) and all 47 signed release artifacts verified cleanly with 100% digest matches.

---

## 4. Adapter Configuration

The adapter supports full configuration through constructor parameters and environment variables:

| Parameter | Environment Variable | Default Value | Description |
|---|---|---|---|
| `events_path` | `MODULE1_EVENTS_PATH` | `<root>/Module 1/data/events.jsonl` | Path to Module 1 `events.jsonl` containing `SourceFrame` records. |
| `health_path` | `MODULE1_HEALTH_PATH` | `<root>/Module 1/data/source_health.jsonl` | Path to Module 1 `source_health.jsonl` containing `SourceHealth` records. |
| `checkpoint_path` | `MODULE1_CHECKPOINT_PATH` | `<root>/Module-6/data/checkpoints/module1_adapter_checkpoint.json` | Persistent JSON checkpoint storing file byte offsets and known event IDs. |
| `nats_url` | `MODULE6_NATS_URL` or `NATS_URL` | `nats://127.0.0.1:4222` | NATS JetStream server connection URL. |
| `stream_name` | `MODULE6_STREAM_NAME` | `HEV_EVENTS` | Authoritative NATS JetStream stream name. |
| `run_id` | `MODULE1_RUN_ID` | `run-m1-<timestamp>` | Execution run ID populated in CommonMessageEnvelope. |
| `producer` | N/A | `"Module 1"` | Authoritative producer string matching `schemas/registry.json`. |
| `poll_interval` | N/A | `1.0` | Sleep interval in seconds during continuous background polling. |
| `batch_size` | N/A | `500` | Maximum number of records processed per file per sync pass. |
| `max_history_event_ids` | N/A | `10000` | Bounded size of the LRU deduplication cache for event IDs. |
| `log_level` | `MODULE1_LOG_LEVEL` | `"INFO"` | Standard Python logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |

---

## 5. Message Mapping and Transformations

### 5.1 SourceFrame Mapping
Module 1's `SourceFrame` records match the frozen `v1/source_frame.json` schema with 100% field parity:

| Inbound Field (`events.jsonl`) | Target Schema Field | Type | Action / Transformation |
|---|---|---|---|
| `event_id` | `payload.event_id` | `string (UUID)` | Preserved directly. Also mapped to envelope `correlation_id` and `causation_id`. |
| `source_id` | `payload.source_id` | `string` | Preserved directly (e.g. `"replay-lab-01"`). |
| `captured_at` | `payload.captured_at` | `string (date-time)` | Preserved directly. |
| `received_at` | `payload.received_at` | `string (date-time)` | Preserved directly. Also used as envelope `produced_at`. |
| `frame_ref` | `payload.frame_ref` | `string` | Preserved directly (e.g. `"data/frames/replay-lab-01/000001.jpg"`). |
| `sequence` | `payload.sequence` | `integer` | Verified as integer. |
| `checksum` | `payload.checksum` | `string` | Preserved directly (`"sha256:<hex>"`). |
| `authorization_status` | `payload.authorization_status` | `string` | Preserved directly (`"authorized"`). |
| `schema_version` | `payload.schema_version` | `string` | Preserved directly (`"v1"`). |
| **NATS Target Subject** | **`hev.v1.source.frame`** | NATS JetStream | Dispatched via `module6.nats_bus.NatsBus`. |

### 5.2 SourceHealth Mapping & Documented Transformation
Module 1's `SourceHealth` outputs `reason: null` when no errors or drops occurred. The frozen contract `v1/source_health.json` strictly requires `reason` to be of type `string`:

| Inbound Field (`source_health.jsonl`) | Target Schema Field | Inbound Value | Transformed Value | Rationale |
|---|---|---|---|---|
| `event_id` | `payload.event_id` | UUID string | Preserved directly | Identity preservation. |
| `source_id` | `payload.source_id` | string | Preserved directly | Source traceability. |
| `state` | `payload.state` | string | Preserved directly | Operational state (`"active"`, `"degraded"`). |
| `last_seen` | `payload.last_seen` | ISO timestamp | Preserved directly | Freshness timestamp. |
| `frame_rate` | `payload.frame_rate` | float | Preserved directly | Ingestion throughput (FPS). |
| `time_offset_ms` | `payload.time_offset_ms` | float | Preserved directly | Clock offset / latency metric. |
| `drop_count` | `payload.drop_count` | integer | Preserved directly | Cumulative dropped frames. |
| **`reason`** | **`payload.reason`** | **`null`** | **`""` (empty string)** | **Unambiguous transformation:** In Module 1, `null` denotes nominal operation without faults. Converting `null` to `""` strictly satisfies the JSON Schema string type requirement without fabricating unverified status text. |
| **NATS Target Subject** | **`hev.v1.source.health`** | NATS JetStream | Dispatched via `module6.nats_bus.NatsBus`. |

---

## 6. Reliable File Processing Guarantees

1. **Complete Record Processing:**  
   The file reader inspects line terminators (`\n` or `\r\n`). If a line lacks a newline terminator, it indicates an in-flight append by Module 1. The reader seeks back to the start of the line and defers consumption until the newline is fully written.
2. **Safe Restart via Atomic Checkpointing:**  
   The adapter maintains byte offsets and line counts per file in `module1_adapter_checkpoint.json`. On restart, the adapter resumes from the exact saved byte offset, skipping already-published records without reprocessing the entire file. Checkpoint files are written to temporary files and atomically replaced to prevent corruption on sudden termination.
3. **Double Deduplication Protection:**  
   - Primary: Byte-offset tracking per input file path.
   - Secondary: A bounded in-memory LRU set and persisted list of the last 10,000 processed `event_id`s. Even if a file is truncated or rotated, previously published event IDs are suppressed.
4. **Non-Invasive Operation:**  
   The adapter opens source files exclusively in read mode (`"rb"`). It never deletes, renames, writes to, or truncates Module 1 data files.
5. **Missing File Resilience:**  
   If configured input files do not exist at startup, the adapter logs a debug message and waits gracefully without raising exceptions.
6. **Publish Error Backpressure:**  
   If a NATS connection error occurs during publishing, the adapter does **not** advance the file byte offset past the unacknowledged record. On the subsequent sync cycle, the record is retried automatically.

---

## 7. Test Results

### 7.1 Adapter Unit & Integration Tests
Command: `.venv\Scripts\pytest.exe Module-6\tests\test_module1_adapter.py -v`

| Test Case | Scenario Verified | Result |
|---|---|---|
| `test_identify_record_type` | Accurately identifies `SourceFrame` and `SourceHealth` from signatures. | **PASSED** |
| `test_source_health_transformation_reason_null_to_string` | Verifies `reason: null` transforms to `""` and preserves provided strings. | **PASSED** |
| `test_valid_source_frame_conversion_and_envelope` | Verifies full envelope creation and schema validation for SourceFrame. | **PASSED** |
| `test_valid_source_health_conversion_and_envelope` | Verifies full envelope creation and schema validation for SourceHealth. | **PASSED** |
| `test_schema_validation_rejection_of_invalid_payload` | Confirms invalid payloads (e.g. missing `frame_ref`) are rejected by validator. | **PASSED** |
| `test_single_pass_sync_with_mock_publisher` | Verifies batch processing across both streams and checkpoint creation. | **PASSED** |
| `test_duplicate_prevention_on_second_sync` | Confirms second sync pass at EOF publishes 0 messages. | **PASSED** |
| `test_restart_resumes_from_checkpoint` | Verifies second adapter instance restores offset and only processes newly appended lines. | **PASSED** |
| `test_incomplete_trailing_line_held_until_complete` | Verifies partial lines without newlines are held until completed. | **PASSED** |
| `test_malformed_records_logged_and_skipped` | Verifies corrupt JSON is logged and skipped without crashing the loop. | **PASSED** |
| `test_missing_files_graceful` | Verifies missing input files produce clean 0-read summaries without errors. | **PASSED** |
| `test_publish_failure_preserves_offset_for_retry` | Confirms NATS exceptions preserve byte offset for retry on next pass. | **PASSED** |
| `test_file_truncation_resets_offset_safely` | Confirms file size shrinkage (log rotation) triggers safe offset reset to 0. | **PASSED** |
| `test_sync_with_real_module1_sample_data` | Verifies sync using real records extracted from Module 1 data files. | **PASSED** |

**Summary: 14 passed in 0.25s (100% green).**

### 7.2 Full Module 6 Regression Suite
Command: `.venv\Scripts\pytest.exe Module-6\tests -v`
- Baseline tests: 327
- Adapter tests: 14
- Total tests executed: **341**
- Passed: **341 (100%)**
- Failed: **0**
- Execution time: 9.73s

---

## 8. Live NATS Verification Results

Verification was performed against a live native NATS server (`nats-server.exe` v2.15.0) with JetStream enabled on `127.0.0.1:4222`:

```
=================================================================
MODULE 6: LIVE NATS END-TO-END VERIFICATION (MODULE 1 ADAPTER)
=================================================================
[1] Connecting subscriber client to NATS JetStream (127.0.0.1:4222)...
[+] Subscriptions established on 'hev.v1.source.frame' and 'hev.v1.source.health'.
[2] Initializing Module 1 Adapter with real Module 1 JSONL streams...
[3] Executing adapter sync_once (publishing batch of 5 records per stream)...
    Records Read      : 10
    Published to NATS : 10
    Validation Errors : 0
    Publish Errors    : 0
[4] Waiting for NATS JetStream delivery to subscribers...
    Delivered to hev.v1.source.frame : 5 messages
    Delivered to hev.v1.source.health: 5 messages
[5] Validating all received messages against authoritative JSON Schemas...
[+] ALL 10 DELIVERED MESSAGES PASSED SCHEMA VALIDATION (0 ERRORS)!
-----------------------------------------------------------------
SAMPLE DELIVERED SOURCE FRAME:
  Envelope Message ID : 524c49fd-86ea-4eb1-a783-7ba9868a4dd4
  Payload Event ID    : 2b8a60f3-5b9f-4b5a-a43c-ffbaf25630aa
  Frame Ref           : data/frames/replay-lab-01/000001.jpg
  Sequence            : 1
  Checksum            : sha256:a2267a1945e21de4216e1f274c6e676e614d1ca8addcc3bd77f6074afa4df5ed
-----------------------------------------------------------------
SAMPLE DELIVERED SOURCE HEALTH:
  Envelope Message ID : 2b5f7d49-998b-4154-9591-d52fcc69f8bc
  Payload Event ID    : 1525d8fd-6ff2-4331-ae27-55f8967d4ce1
  State               : active
  Frame Rate          : 1.0 FPS
  Transformed Reason  : "" (valid string)
-----------------------------------------------------------------
[+] LIVE NATS INTEGRATION VERIFIED WITH 100% SUCCESS.
```

---

## 9. Known Limitations & Operational Considerations

1. **File-Tailing Latency:**  
   Because Module 1 writes records to disk via `LocalPublisher`, there is a minor latency between frame write and adapter poll (bounded by `--poll-interval`, default 1.0s). For lower latency, `--poll-interval 0.1` or direct publisher injection can be used.
2. **Binary Frame Storage Accessibility:**  
   `SourceFrame` contains `frame_ref` (e.g. `data/frames/replay-lab-01/000001.jpg`). Downstream consumers (Module 2) must execute in an environment where `frame_ref` paths are resolvable (e.g., shared filesystem, bind mount, or absolute path configuration).
3. **Deduplication Memory Cap:**  
   The LRU event ID cache defaults to 10,000 entries. For streams processing millions of events across continuous operations, primary deduplication relies on file byte offsets, while the event ID cache handles file rotation boundaries.

---

## 10. Operator Instructions: Starting the Integration

### Prerequisites
1. Ensure the Python virtual environment is active.
2. Ensure `nats-server` is available on the system.

### Step 1: Start the Local NATS Server
```powershell
python Module-6/scripts/manage_native_nats.py start
```
Verify status:
```powershell
python Module-6/scripts/manage_native_nats.py status
```

### Step 2: Start Module 1 Ingestion Service
```powershell
cd "Module 1"
python -m uvicorn module1.main:app --host 127.0.0.1 --port 8000
```

### Step 3: Run the Module 1 Integration Adapter
**Option A: Single sync pass (sync all pending records and exit):**
```powershell
python Module-6/scripts/run_module1_adapter.py --once
```

**Option B: Continuous background polling (recommended for live operations):**
```powershell
python Module-6/scripts/run_module1_adapter.py --continuous --poll-interval 1.0
```

### Step 4: Run Live End-to-End Verification
```powershell
python Module-6/scripts/verify_module1_live_nats.py
```

### Step 5: Stop the NATS Server (When Complete)
```powershell
python Module-6/scripts/manage_native_nats.py stop
```

---

## 11. Conclusion

Module 1 is now fully integrated with Module 6's NATS JetStream integration bus. The adapter is robust, non-invasive, schema-strict, and 100% verified against live NATS JetStream infrastructure. Downstream consumers (Module 2 and Module 6 HealthAggregator) can now reliably consume real optical ingestion events directly from the integration bus.

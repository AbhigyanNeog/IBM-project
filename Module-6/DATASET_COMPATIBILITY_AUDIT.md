# Module 6 — Dataset Compatibility Audit Report

**Document ID:** `DATASET_COMPATIBILITY_AUDIT.md`  
**System:** NEXORA — Hierarchical AI System for Live Multi-Source Spatial Intelligence and Human-Approved Planning  
**Component:** Module 6 — Integration, Deployment, and Assurance  
**Target Upstream Module:** Module 2 — Unit AI and Local Event Production  
**Audit Date:** 2026-10-30  
**Contract Version:** 1.0.0 (Frozen)  
**Classification:** Internal Technical Architecture & Assurance Document  
**Status:** COMPLETE AUDIT — NO PROJECT CODE MODIFIED  

---

## Executive Summary

Module 2 (Unit AI and Local Event Production) has updated its dataset architecture to support fine-tuning, multi-object tracking, aerial edge detection, and regional spatial awareness. The updated dataset requirements consist of seven specific assets:
1. `MOT17.zip` (Ground tracking benchmark archive)
2. `MOT17Labels.zip` (Ground truth & detection labels archive)
3. `VisDrone-DET trainset` (~1.44 GB)
4. `VisDrone-DET valset` (~0.07 GB)
5. `VisDrone-MOT trainset` (~7.53 GB)
6. `VisDrone-MOT valset` (~1.48 GB)
7. `OpenStreetMap Southern Zone` (~532 MB, `.osm.pbf`)

As the engineering team responsible for **Module 6 (Integration, Deployment, and Assurance)**, this audit evaluates the compatibility of Module 6's current dataset foundation, bus adapters, message contracts, telemetry pipelines, API gateway, and NEXORA operations dashboard against this updated architecture.

### Key Audit Findings

| Audit Check | Status | Key Finding |
|---|---|---|
| **1. MOT17 Adapter Support** | **PARTIAL** | The adapter logic supports standard unpacked MOT17 sequence hierarchies (`seqinfo.ini`, `gt/gt.txt`), but operates strictly on an in-house synthetic fixture (`mot17_synthetic`). It cannot ingest `.zip` archives directly, nor verify multi-archive pairing (`MOT17.zip` + `MOT17Labels.zip`). |
| **2. Multi-Dataset Tracking** | **DEFICIENT** | `Module-6/datasets/manifest.json` contains generic, unpopulated placeholders for `mot17`, `visdrone`, and `osm_india`. It lacks individual records for DET vs MOT tasks, train vs validation splits, archive sizes, and file counts. |
| **3. Path, Checksum & Split Records** | **DEFICIENT** | Checksum and path fields for all seven datasets are currently blank (`""`) or zero (`0`). The manifest validator schema enforces required fields but does not model dataset `split`, `task_type`, or `archive_format`. |
| **4. Message Traceability** | **COMPLIANT VIA CONTRACT** | Frozen v1 message envelopes provide robust runtime lineage (`run_id`, `correlation_id`, `causation_id`, `parent_frame_id`, `model_id`, `model_hash`). In accordance with frozen contract rules, raw dataset provenance is traced through upstream `SourceFrame` lineage and `ServiceHealth.details`, not by mutating `UnitEventPayload`. |
| **5. NATS Bus Payload Protection** | **VERIFIED CLEAN** | Large images and dataset archives are strictly kept off NATS. `SourceFrame` carries only URI/path strings (`frame_ref`) and file digests (`checksum`), while `UnitEvent` transmits normalized bounding coordinates and classification metadata only. Zero image binaries or dataset archives travel over NATS JetStream. |
| **6. UnitEvent Validation & Capture** | **100% OPERATIONAL** | Empirical execution verified that Module 6's JSON Schema validator (`validate_message`) and capture engine validate actual Module 2 `UnitEvent` records without errors (16/16 adapter tests, 19/19 capture/replay tests pass). |
| **7. OpenStreetMap (OSM) Architecture** | **ARCHITECTURALLY CLARIFIED** | Module 2 must not parse `.osm.pbf` at runtime. Spatial map processing is owned downstream by **Module 3** (geospatial risk fusion) and **Module 5** (tactical GIS projection). Module 6 owns offline dataset hash verification and air-gapped static map serving via API Gateway. |
| **8. Health Monitoring & Dashboard** | **REQUIRES ENHANCEMENT** | `HealthAggregator` can ingest dataset metadata inside `ServiceHealth.details` without schema modification. The API Gateway requires a new read-only `/api/datasets` endpoint, and the NEXORA dashboard requires a dedicated Dataset Assurance view. |

---

## 1. Existing Implementation Overview

Module 6 provides the integration bus, contract assurance, offline dataset verification, deployment orchestration, and operational visibility for the NEXORA platform.

```
+----------------------------------------------------------------------------------------------------+
|                                    MODULE 6 SYSTEM ARCHITECTURE                                    |
|                                                                                                    |
|  [NATS JetStream Bus]  <--- stream: HEV_EVENTS (9 Frozen v1 Message Subjects)                      |
|       │                                                                                            |
|       ├──> [TopicRegistry]         Authoritative registry derived from schemas/registry.json       |
|       ├──> [Validator Engine]      Draft 2020-12 JSON Schema validation (v1 contracts)             |
|       ├──> [Capture / Replay]      Deterministic JSONL recording and replaying                     |
|       ├──> [Health Aggregator]     Centralized ServiceHealth heartbeat tracking & stale detection  |
|       ├──> [Module Adapters]       Non-invasive adapters for Modules 1, 2, 3, 4, and 5             |
|       ├──> [API Gateway]           FastAPI REST & SSE bridge (/api/overview, /api/health, etc.)    |
|       └──> [NEXORA Dashboard]      Vanilla JS Single-Page Tactical & Assurance Console             |
|                                                                                                    |
|  [Offline Dataset Foundation]                                                                      |
|       ├──> [datasets/manifest.json]  Air-gapped registry of imported/specified datasets           |
|       ├──> [dataset_checksum.py]     Deterministic file SHA-256 and directory composite hashing   |
|       ├──> [dataset_manifest.py]     Schema validation & disk checksum verification engine         |
|       ├──> [dataset_adapter.py]      Abstract DatasetAdapter base class & factory                  |
|       └──> [mot17_adapter.py]        Offline MOT17 directory discovery & annotation parser         |
+----------------------------------------------------------------------------------------------------+
```

### 1.1 Offline Dataset Utilities & Adapters
- [`Module-6/src/module6/dataset_checksum.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_checksum.py): Computes chunked SHA-256 digests for individual files and deterministic composite hashes for directory hierarchies (sorting POSIX relative paths and file digests).
- [`Module-6/src/module6/dataset_manifest.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_manifest.py): Validates `datasets/manifest.json` against required fields (`dataset_id`, `dataset_name`, `source`, `source_url`, `license`, `local_path`, `file_count`, `total_size_bytes`, `sha256`, `imported_at`, `notes`) and compares disk bytes to recorded hashes.
- [`Module-6/src/module6/dataset_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_adapter.py): Defines the abstract `DatasetAdapter` base class and provides `JsonlDatasetAdapter` and `create_dataset_adapter` factory.
- [`Module-6/src/module6/mot17_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/mot17_adapter.py): Concrete adapter for parsing offline MOT17 sequence folders (`seqinfo.ini`, `gt/gt.txt`, `det/det.txt`). Normalizes raw annotations into standardized internal records containing bounding box, track ID, frame number, and confidence.
- [`Module-6/datasets/manifest.json`](file:///e:/IBM%20project/Module-6/datasets/manifest.json): Contains six dataset records (`sample_synthetic`, `mot17`, `visdrone`, `opensky`, `celestrak`, `osm_india`). Only `sample_synthetic` is populated with real hashes and paths; the remaining entries are marked `"SPECIFIED ONLY - NOT IMPORTED LOCALLY"`.

### 1.2 Module 2 Integration Adapter
- [`Module-6/src/module6/adapters/module2_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/module2_adapter.py): Non-invasive adapter that subscribes to `hev.v1.source.frame`, resolves local frame images on disk via `frame_ref`, validates checksums, executes Module 2's real `UnitDetector` (YOLOv8n) and `IOUTracker`, evaluates `LocalRuleEngine`, builds `UnitEvent` envelopes, and publishes them to `hev.v1.unit.event`.

### 1.3 Message Schemas & Contracts
- Authoritative Draft 2020-12 JSON Schemas located in `Module-6/schemas/v1/`:
  - [`envelope.json`](file:///e:/IBM%20project/Module-6/schemas/v1/envelope.json): Common message envelope (`message_id`, `message_type`, `schema_version`, `run_id`, `producer`, `produced_at`, `correlation_id`, `causation_id`, `payload`).
  - [`source_frame.json`](file:///e:/IBM%20project/Module-6/schemas/v1/source_frame.json): Optical frame acquisition metadata (`event_id`, `source_id`, `captured_at`, `received_at`, `frame_ref`, `sequence`, `checksum`, `authorization_status`).
  - [`unit_event.json`](file:///e:/IBM%20project/Module-6/schemas/v1/unit_event.json): Edge AI inference metadata (`event_id`, `parent_frame_id`, `model_id`, `model_hash`, `class`, `track_id`, `confidence`, `region`, `observed_at`).
  - [`service_health.json`](file:///e:/IBM%20project/Module-6/schemas/v1/service_health.json): Telemetry status (`event_id`, `service_id`, `state`, `version`, `checked_at`, `details`).

### 1.4 Capture, Replay & Health Infrastructure
- [`Module-6/src/module6/capture.py`](file:///e:/IBM%20project/Module-6/src/module6/capture.py): Captures live NATS messages into JSONL files with automatic manifest generation.
- [`Module-6/src/module6/replay.py`](file:///e:/IBM%20project/Module-6/src/module6/replay.py): Validates and replays captured JSONL streams into NATS with rate control.
- [`Module-6/src/module6/health_aggregator.py`](file:///e:/IBM%20project/Module-6/src/module6/health_aggregator.py): Tracks per-service heartbeat freshness, detects stale nodes, and computes system-wide health summaries.

### 1.5 API Gateway & Frontend
- [`Module-6/src/module6/gateway.py`](file:///e:/IBM%20project/Module-6/src/module6/gateway.py): Unified FastAPI REST/SSE server exposing `/health`, `/ready`, `/api/overview`, `/api/health`, `/api/alerts`, `/api/recommendations`, `/api/decisions`, `/api/sop`, `/api/messages`, `/api/registry`, and `/api/audit`.
- [`Module-6/frontend/index.html`](file:///e:/IBM%20project/Module-6/frontend/index.html) and [`Module-6/frontend/js/dashboard.js`](file:///e:/IBM%20project/Module-6/frontend/js/dashboard.js): Five primary navigation views: *Overview*, *Live Activity*, *System Health*, *Message Registry*, and *Audit & Assurance*.

---

## 2. Dataset Compatibility Analysis

The table below summarizes the compatibility of Module 6's existing mechanisms with the seven updated datasets required by Module 2:

| Dataset Asset | Format / Approx Size | Primary Operational Purpose | Module 6 Ingestion Capability | Checksum Tracking Support | Compatibility Status |
|---|---|---|---|---|---|
| **1. MOT17.zip** | Compressed ZIP (~5.5 GB) | Ground pedestrian & vehicle multi-object tracking | **Unsupported as ZIP**. `Mot17DatasetAdapter` requires extracted directory tree. | Single-file SHA-256 supported via `calculate_sha256()`; composite directory hash supported after extraction. | **Partially Compatible** (Requires manual unzip or archive-aware utility) |
| **2. MOT17Labels.zip** | Compressed ZIP (~15 MB) | Ground truth tracks & baseline detections | **Unsupported as ZIP**. Adapter expects annotations placed in `<seq>/gt/gt.txt`. | Single-file SHA-256 supported via `calculate_sha256()`. | **Partially Compatible** (Requires extraction and merging into sequence folders) |
| **3. VisDrone-DET trainset** | Image folder + TXT labels (~1.44 GB) | Static aerial vehicle & pedestrian edge detection training | **No Adapter Available**. Standard factory falls back to JSONL parser. | Full composite directory SHA-256 supported via `calculate_dataset_checksums()`. | **Incompatible Ingestion / Compatible Integrity** |
| **4. VisDrone-DET valset** | Image folder + TXT labels (~0.07 GB) | Static aerial detection model validation & mAP evaluation | **No Adapter Available**. Same as DET trainset. | Full composite directory SHA-256 supported via `calculate_dataset_checksums()`. | **Incompatible Ingestion / Compatible Integrity** |
| **5. VisDrone-MOT trainset** | Video frame folders + TXT labels (~7.53 GB) | Aerial multi-object tracking & association training | **No Adapter Available**. Format differs slightly from standard MOTChallenge format. | Full composite directory SHA-256 supported via `calculate_dataset_checksums()`. | **Incompatible Ingestion / Compatible Integrity** |
| **6. VisDrone-MOT valset** | Video frame folders + TXT labels (~1.48 GB) | Aerial multi-object tracking validation & MOTA evaluation | **No Adapter Available**. Same as MOT trainset. | Full composite directory SHA-256 supported via `calculate_dataset_checksums()`. | **Incompatible Ingestion / Compatible Integrity** |
| **7. OpenStreetMap Southern Zone** | Protocolbuffer Binary (`.osm.pbf`) (~532 MB) | Regional geospatial topology, road network, boundaries | **No GIS Parser in M6**. Ingestion/rendering belongs in Module 3/5. | Single-file binary SHA-256 fully supported via `calculate_sha256()`. | **Compatible Integrity / Out-of-Scope Bus Streaming** |

---

## 3. Detailed Gap Analysis & Audit Checks

### Check 1: MOT17 Offline Adapter Capabilities
- **Current State:** The adapter class [`Mot17DatasetAdapter`](file:///e:/IBM%20project/Module-6/src/module6/mot17_adapter.py#L27-L125) was constructed to discover sequence directories containing `seqinfo.ini` and `gt/gt.txt` or `det/det.txt`.
- **Finding:**
  1. The repository currently bundles **only** a tiny 3-frame synthetic fixture (`fixtures/datasets/mot17_synthetic/train/MOT17-02-FRCNN-SYNTHETIC`).
  2. If pointed to `MOT17.zip` or `MOT17Labels.zip`, `detect_structure()` returns `False` immediately with the error: `"Target path is not a directory"`.
  3. The real MOT17 benchmark distribution is split across two separate zip archives (`MOT17.zip` for images and `MOT17Labels.zip` for labels). To be usable by the current adapter, both archives must be manually extracted and merged into a unified directory tree where each sequence contains both its `img1/` folder and `gt/gt.txt`.
  4. The adapter has no automated extraction, zip-streaming, or multi-archive pairing verification.

### Check 2: Multi-Dataset Tracking Coverage
- **Current State:** [`Module-6/datasets/manifest.json`](file:///e:/IBM%20project/Module-6/datasets/manifest.json#L32-L44) contains a single placeholder entry for `"visdrone"`:
  ```json
  {
    "dataset_id": "visdrone",
    "dataset_name": "VisDrone Benchmark Aerial Video and Image Dataset",
    "local_path": "",
    "file_count": 0,
    "total_size_bytes": 0,
    "sha256": "",
    "notes": "Supported PS-1 aerial drone surveillance source. Status: SPECIFIED ONLY - NOT IMPORTED LOCALLY. Air-gapped manual import pending."
  }
  ```
- **Finding:**
  1. Module 6 currently treats VisDrone as a single monolithic entity.
  2. In reality, VisDrone has four distinct dataset components: DET train (~1.44 GB), DET val (~0.07 GB), MOT train (~7.53 GB), and MOT val (~1.48 GB). Each component has a distinct file tree, byte count, SHA-256 composite hash, and annotation schema.
  3. `create_dataset_adapter()` does not recognize VisDrone formats and falls back to `JsonlDatasetAdapter`, which fails upon encountering VisDrone CSV/TXT annotation files.
  4. OpenStreetMap is tracked only as a generic `"osm_india"` placeholder rather than the specific `"osm_southern_zone"` `.osm.pbf` file.

### Check 3: Checksum, Path, Version, and Split Recording
- **Current State:** Manifest fields are governed by `REQUIRED_DATASET_FIELDS` in [`dataset_manifest.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_manifest.py#L21-L33).
- **Finding:**
  1. All entries for MOT17, VisDrone, and OSM have empty strings for `local_path`, `sha256`, and `imported_at`, and `0` for `file_count` and `total_size_bytes`.
  2. The manifest schema lacks first-class fields for `split` (`train`, `val`, `test`), `task_type` (`detection`, `tracking`, `geospatial`), `dataset_version`, and archive metadata (`archive_filename`, `archive_sha256`).
  3. Without these fields, Module 6 cannot independently verify whether a model was evaluated against the validation split or contaminated by training split data.

### Check 4: Output Message Traceability
- **Current State:** Module 2 publishes `UnitEvent` envelopes to `hev.v1.unit.event`.
- **Finding:**
  1. The frozen `CommonMessageEnvelope` strictly guarantees run traceability:
     - `run_id`: Carries the execution session identifier (e.g. `run-m2-20261030-140000`).
     - `correlation_id` & `causation_id`: Preserve the end-to-end trace ID linking back to the origin `SourceFrame`.
  2. The `UnitEventPayload` guarantees model lineage:
     - `model_id`: String identifying model architecture and threshold (`yolov8n:0.35:cpu`).
     - `model_hash`: Cryptographic SHA-256 of the active weights file (`sha256:f59b3d...`).
     - `parent_frame_id`: Direct pointer to `SourceFrame.event_id`.
  3. In accordance with the strict rule *"Do not modify frozen message contracts"*, dataset identifiers (e.g. `dataset_id: "visdrone-mot-val"`) must **not** be injected directly into `UnitEventPayload`.
  4. Traceability from inference back to dataset is achieved through two standard architectural mechanisms:
     - **Upstream Frame Lineage:** `parent_frame_id` resolves to the `SourceFrame`, which contains `source_id` (e.g. `mot17-02-dpm` or `visdrone-val-01`) and the raw frame's cryptographic `checksum`.
     - **ServiceHealth Telemetry:** Module 2's heartbeat reports its active benchmark dataset, weights hash, and dataset verification status in the extensible `ServiceHealth.details` dictionary.

### Check 5: NATS Bus Transmission Safeguards
- **Current State:** NATS JetStream stream `HEV_EVENTS` operates with a default payload size buffer designed for low-latency JSON messaging.
- **Finding:**
  1. Inspection of [`Module-6/schemas/v1/source_frame.json`](file:///e:/IBM%20project/Module-6/schemas/v1/source_frame.json#L39-L53) and [`module2_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/adapters/module2_adapter.py#L440-L490) confirms that `SourceFrame` carries only a filesystem reference string (`frame_ref`) and a 64-character hex hash (`checksum`). Raw JPEG/PNG image bytes are read directly from disk by OpenCV (`cv2.imread`).
  2. In `UnitEvent`, detections are represented as normalized floating-point rectangles (`region: {x, y, width, height}`) and numeric confidence scores.
  3. Multi-gigabyte dataset archives (`VisDrone-MOT` ~7.53 GB, `VisDrone-DET` ~1.44 GB, `MOT17` ~5.5 GB) and the 532 MB OpenStreetMap binary are **never** transmitted through NATS JetStream.
  4. This architecture fully satisfies the zero-copy, air-gapped performance requirements.

### Check 6: Validation and Capture of Actual Module 2 UnitEvents
- **Current State:** Module 2 outputs real detections via `unit_ai_service.py` to `Module 2/data/unit_events/cam-tabletop-photo.jsonl`.
- **Finding (Empirical Verification Executed):**
  1. Runtime execution of `validate_message()` against actual lines from `Module 2/data/unit_events/cam-tabletop-photo.jsonl` returned `Valid: True Errors: []`.
  2. Execution of the dedicated adapter test suite ([`Module-6/tests/test_module2_adapter.py`](file:///e:/IBM%20project/Module-6/tests/test_module2_adapter.py)) passed **16/16 tests** in 12.30s on Python 3.13.
  3. Execution of [`Module-6/tests/test_capture_replay.py`](file:///e:/IBM%20project/Module-6/tests/test_capture_replay.py) passed **19/19 tests** in 2.88s, confirming that `MessageCapture` correctly serializes incoming `UnitEvent` envelopes to disk and `MessageReplayer` can replay them with exact bit-level fidelity.

### Check 7: OpenStreetMap Representation and Module Ownership
- **Finding:**
  1. **Functional Ownership:** Module 2 is an edge vision processor (YOLOv8n object detection and IOU tracking in normalized 2D image coordinates). Module 2 **must not** parse `.osm.pbf` files or execute GIS map projection on edge inference nodes.
  2. **Downstream Ownership:**
     - **Module 3 (Domain Fusion / Risk Scorer):** Consumes spatial features (e.g. restricted zones, perimeter boundaries, building footprints) to evaluate spatial risk rules and cross-camera georeferenced tracking.
     - **Module 5 (Shared Operational Picture):** Consumes map geometry to project tactical tracks, alert markers, and camera field-of-view polygons onto a real-world map layer for human commanders.
  3. **Module 6 Integration Boundary:**
     - Module 6 is responsible for air-gapped cryptographic integrity: tracking `OpenStreetMap Southern Zone` (~532 MB, `.osm.pbf`) in `datasets/manifest.json` and verifying its SHA-256 hash.
     - The `.osm.pbf` binary **must never** be published onto NATS JetStream topics.
     - If the dashboard requires map tiles offline, Module 6's API Gateway can serve pre-rendered static vector/raster tiles via standard HTTP GET endpoints (`/static/tiles/{z}/{x}/{y}.pbf`), bypassing NATS entirely.

### Check 8: Health Monitoring and NEXORA Dashboard
- **Finding:**
  1. **Health Aggregator:** [`health_aggregator.py`](file:///e:/IBM%20project/Module-6/src/module6/health_aggregator.py#L44) accepts `details: Union[dict[str, Any], str]`. Module 2 can immediately publish active dataset IDs, weights SHA-256 hashes, and verification flags inside `details` without violating [`v1/service_health.json`](file:///e:/IBM%20project/Module-6/schemas/v1/service_health.json#L41-L44).
  2. **API Gateway:** [`gateway.py`](file:///e:/IBM%20project/Module-6/src/module6/gateway.py) provides endpoints for alerts, recommendations, decisions, and system health, but has **no endpoint** to query offline dataset manifest entries or checksum verification results.
  3. **NEXORA Dashboard:** [`index.html`](file:///e:/IBM%20project/Module-6/frontend/index.html) and [`dashboard.js`](file:///e:/IBM%20project/Module-6/frontend/js/dashboard.js) currently have five tabs (*Overview*, *Live Activity*, *System Health*, *Message Registry*, *Audit*). There is no UI widget or view displaying:
     - List of air-gapped datasets and their import status.
     - Integrity status (PASS / FAIL / UNIMPORTED) and SHA-256 verification badges.
     - Model-to-dataset training and validation provenance.

---

## 4. Required Module 6 Changes

To support Module 2's updated dataset architecture without modifying frozen schemas or violating producer-consumer ownership, the following changes are required in Module 6:

```
+----------------------------------------------------------------------------------------------------+
|                                    REQUIRED MODULE 6 ENHANCEMENTS                                  |
|                                                                                                    |
|  1. Dataset Manifest Registry (Module-6/datasets/manifest.json)                                    |
|     - Split monolithic 'visdrone' into 4 granular entries (DET train, DET val, MOT train, MOT val)  |
|     - Split 'mot17' into archive entries (MOT17.zip, MOT17Labels.zip) & extracted sequence directory|
|     - Replace generic 'osm_india' with specific 'osm_southern_zone' (.osm.pbf)                     |
|     - Record verified file sizes, paths, and SHA-256 digests once datasets are imported            |
|                                                                                                    |
|  2. Archive-Aware Integrity Utilities (Module-6/src/module6/dataset_manifest.py)                   |
|     - Add support for archive-level verification (.zip, .osm.pbf single files) alongside           |
|       directory composite hashing                                                                  |
|     - Add optional split awareness ('train', 'val', 'test') to manifest entry helper methods       |
|                                                                                                    |
|  3. Adapter Factory Expansion (Module-6/src/module6/dataset_adapter.py)                            |
|     - Enhance create_dataset_adapter() to recognize VisDrone and MOT17 sub-types cleanly          |
|     - Provide clear informative errors if unextracted archives are supplied                       |
|                                                                                                    |
|  4. API Gateway Endpoints (Module-6/src/module6/gateway.py)                                        |
|     - Add GET /api/datasets: Expose loaded dataset catalog, import states, and checksum results     |
|     - Add POST /api/datasets/verify/{dataset_id}: Trigger live background SHA-256 verification     |
|                                                                                                    |
|  5. NEXORA Dashboard Integration (Module-6/frontend/js/dashboard.js, index.html)                  |
|     - Add 'Dataset Assurance' sub-view or status card under System Health / Audit                  |
|     - Surface Model Provenance: Display active weights SHA-256 and verified training split badges  |
|                                                                                                    |
|  6. Test Suite & Verification Scripts                                                              |
|     - Add test_visdrone_manifest_entries() and test_osm_manifest_entry()                           |
|     - Update demo_offline_dataset.py to demonstrate multi-dataset verification                     |
+----------------------------------------------------------------------------------------------------+
```

### Architectural Guardrails Strictly Enforced
- **Frozen Contracts Inviolate:** No modifications to `v1/envelope.json`, `v1/source_frame.json`, `v1/unit_event.json`, or `v1/service_health.json`.
- **Zero Raw Data on NATS:** Zero `.zip`, `.pbf`, or binary image data will be transmitted on the message bus.
- **Producer-Consumer Integrity:** Module 2 remains the sole producer of `UnitEvent`; Module 6 remains the aggregator, gateway, and assurance authority.

---

## 5. Files That May Need Modification

The table below lists all Module 6 files identified for enhancement, along with the nature of the change, purpose, and risk analysis:

| Target File | Component | Action | Proposed Change Description | Regression Risk |
|:---|:---|:---:|:---|:---:|
| [`Module-6/datasets/manifest.json`](file:///e:/IBM%20project/Module-6/datasets/manifest.json) | Dataset Registry | **Update** | Expand dataset array to register individual entries for `mot17_archive`, `mot17_labels`, `mot17_extracted`, `visdrone_det_train`, `visdrone_det_val`, `visdrone_mot_train`, `visdrone_mot_val`, and `osm_southern_zone`. | Low |
| [`Module-6/src/module6/dataset_manifest.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_manifest.py) | Manifest Engine | **Update** | Support single-file archive verification (`.zip`, `.pbf`) alongside directory composite hashing in `verify_dataset_checksum()`. Allow optional metadata fields (`split`, `format`) while keeping `REQUIRED_DATASET_FIELDS` backward-compatible. | Low |
| [`Module-6/src/module6/dataset_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_adapter.py) | Adapter Factory | **Update** | Enhance `create_dataset_adapter()` to support `visdrone` identifiers and provide descriptive warnings when an unextracted `.zip` file is passed. | Low |
| [`Module-6/src/module6/mot17_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/mot17_adapter.py) | MOT17 Adapter | **Update** | Add helper method `verify_archive_pair(images_zip, labels_zip)` to verify zip hashes prior to extraction; ensure unzipped merged directory detection remains robust. | Low |
| [`Module-6/src/module6/gateway.py`](file:///e:/IBM%20project/Module-6/src/module6/gateway.py) | API Gateway | **Update** | Add REST endpoints: `GET /api/datasets` (returns manifest records and import status) and `POST /api/datasets/verify/{dataset_id}` (triggers cryptographic verification). | Very Low |
| [`Module-6/frontend/index.html`](file:///e:/IBM%20project/Module-6/frontend/index.html) | Operations UI | **Update** | Add a "Dataset Provenance & Assurance" section to the Audit view or System Health view, with visual status pills for each dataset. | Very Low |
| [`Module-6/frontend/js/dashboard.js`](file:///e:/IBM%20project/Module-6/frontend/js/dashboard.js) | UI Controller | **Update** | Fetch `/api/datasets` on load and render dataset inventory cards, showing file sizes, SHA-256 verification badges, and import timestamps. | Very Low |
| [`Module-6/frontend/js/api.js`](file:///e:/IBM%20project/Module-6/frontend/js/api.js) | UI API Client | **Update** | Add `getDatasets()` and `verifyDataset(id)` client fetch methods. | Very Low |
| [`Module-6/tests/test_dataset_foundation.py`](file:///e:/IBM%20project/Module-6/tests/test_dataset_foundation.py) | Test Suite | **Update** | Add unit tests covering granular VisDrone manifest validation, `.osm.pbf` single-file checksum verification, and archive verification helpers. | Very Low |
| [`Module-6/tests/test_gateway.py`](file:///e:/IBM%20project/Module-6/tests/test_gateway.py) | Test Suite | **Update** | Add API test asserting `GET /api/datasets` returns the 200 OK schema with registered datasets. | Very Low |

---

## 6. Required Coordination with Module 2

To maintain seamless integration between Module 2 and Module 6, the following interface contracts and operational agreements must be coordinated:

```
+----------------------------------------------------------------------------------------------------+
|                                  COORDINATION TOUCHPOINTS WITH MODULE 2                            |
|                                                                                                    |
|  1. Canonical Local Directory Structure                                                            |
|     Agree on standard air-gapped storage paths:                                                    |
|     - Raw Archives:        datasets/raw/MOT17.zip, datasets/raw/VisDrone2019-DET-train.zip, etc.   |
|     - Extracted Sequences: datasets/processed/MOT17/{train,test}/<seq>/                           |
|     - Extracted VisDrone:  datasets/processed/VisDrone-DET/{train,val}/images/                    |
|     - OSM Map Extract:     datasets/processed/osm/southern-zone.osm.pbf                           |
|                                                                                                    |
|  2. Archive Extraction Policy                                                                      |
|     Confirm that Module 2 or the deployment automation script extracts MOT17.zip and              |
|     MOT17Labels.zip into the standard MOTChallenge directory hierarchy prior to running offline   |
|     adapters or replay services.                                                                   |
|                                                                                                    |
|  3. Model Checksum & Training Lineage Attestation                                                  |
|     When Module 2 updates weights (e.g. fine-tuned on VisDrone-DET trainset), Module 2 must       |
|     publish the new weights SHA-256 in its MODEL_CARD.md and in UnitEventPayload.model_hash.       |
|     Module 2 should document which dataset splits were used for training vs validation.           |
|                                                                                                    |
|  4. ServiceHealth Telemetry Keys                                                                   |
|     Standardize the keys reported in ServiceHealth.details:                                        |
|     {                                                                                              |
|       "model_id": "yolov8n-visdrone:0.35:cpu",                                                     |
|       "model_hash": "sha256:<64 hex>",                                                             |
|       "active_dataset": "visdrone-mot-val",                                                        |
|       "dataset_verified": true,                                                                    |
|       "fps": 5.2,                                                                                  |
|       "latency_p50_ms": 192.4                                                                      |
|     }                                                                                              |
|                                                                                                    |
|  5. OpenStreetMap Integration Demarcation                                                          |
|     Formalize agreement that Module 2 does not parse .osm.pbf. If Module 2 needs local ROI         |
|     coordinates derived from OSM, Module 3 or Module 5 will provide normalized geometric polygons   |
|     via configuration files (e.g. SourceRuleConfig.restricted_zones), keeping Module 2 lightweight.|
+----------------------------------------------------------------------------------------------------+
```

---

## 7. Prioritized Implementation Plan

Following the completion and review of this audit report, the required changes in Module 6 should be executed according to the four prioritized phases below:

```
+───────────────────────────────────────────────────────────────────────────────────────────────────+
|                                    PHASED IMPLEMENTATION ROADMAP                                  |
|                                                                                                   |
|  PHASE 1: Manifest Specification & Archive Integrity Utilities                     [Priority: HIGH]
|  ├─ Expand Module-6/datasets/manifest.json with all 7 granular dataset entries                     |
|  ├─ Update dataset_manifest.py to support single-file archive checksums (.zip, .osm.pbf)           |
|  └─ Add unit tests in test_dataset_foundation.py verifying multi-dataset manifest structure       |
|                                                                                                   |
|  PHASE 2: Adapter Factory & Ingestion Safety Gates                              [Priority: HIGH]
|  ├─ Update create_dataset_adapter() in dataset_adapter.py to recognize VisDrone & MOT17 sub-types|
|  ├─ Add Mot17DatasetAdapter.verify_archive_pair() helper in mot17_adapter.py                      |
|  └─ Verify that missing/unextracted datasets produce actionable diagnostics without crashing      |
|                                                                                                   |
|  PHASE 3: API Gateway & Health Telemetry Surfacing                            [Priority: MEDIUM]
|  ├─ Implement GET /api/datasets and POST /api/datasets/verify/{dataset_id} in gateway.py          |
|  ├─ Update test_gateway.py with automated endpoint contract tests                                |
|  └─ Verify HealthAggregator cleanly captures active_dataset and model_hash from ServiceHealth     |
|                                                                                                   |
|  PHASE 4: NEXORA Dashboard UI & End-to-End Assurance Verification                [Priority: LOW]
|  ├─ Add Dataset Assurance inventory table to NEXORA frontend (index.html, dashboard.js, api.js)   |
|  ├─ Surface active model_hash and dataset verification badge in Module 2 Health card             |
|  ├─ Run complete regression suite (pytest Module-6/tests/ -v) to confirm 100% pass rate           |
|  └─ Update Module 6 documentation and generate updated assurance evidence index                  |
+───────────────────────────────────────────────────────────────────────────────────────────────────+
```

### Phase Details

#### Phase 1: Manifest Specification & Archive Integrity Utilities (Priority: High)
- **Goal:** Enable Module 6 to track all seven assets with cryptographic precision.
- **Tasks:**
  1. Update [`Module-6/datasets/manifest.json`](file:///e:/IBM%20project/Module-6/datasets/manifest.json) to define distinct entries for:
     - `mot17_archive` (`MOT17.zip`, ~5.5 GB)
     - `mot17_labels` (`MOT17Labels.zip`, ~15 MB)
     - `mot17_extracted` (merged sequence folder)
     - `visdrone_det_train` (~1.44 GB)
     - `visdrone_det_val` (~0.07 GB)
     - `visdrone_mot_train` (~7.53 GB)
     - `visdrone_mot_val` (~1.48 GB)
     - `osm_southern_zone` (`.osm.pbf`, ~532 MB)
  2. Enhance [`dataset_manifest.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_manifest.py) to compute and compare SHA-256 for single-file archives (`.zip`, `.pbf`) as well as composite directories.
  3. Validate against [`test_dataset_foundation.py`](file:///e:/IBM%20project/Module-6/tests/test_dataset_foundation.py).

#### Phase 2: Adapter Factory & Ingestion Safety Gates (Priority: High)
- **Goal:** Ensure dataset adapters handle multi-dataset configurations safely without unexpected errors.
- **Tasks:**
  1. Enhance [`dataset_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/dataset_adapter.py) factory to route VisDrone dataset IDs cleanly and provide clear instructions when extracted directories are required.
  2. Add archive pair verification logic in [`mot17_adapter.py`](file:///e:/IBM%20project/Module-6/src/module6/mot17_adapter.py).
  3. Validate against [`test_mot17_adapter.py`](file:///e:/IBM%20project/Module-6/tests/test_mot17_adapter.py).

#### Phase 3: API Gateway & Health Telemetry Surfacing (Priority: Medium)
- **Goal:** Expose dataset provenance and verification states via the API Gateway.
- **Tasks:**
  1. Add `GET /api/datasets` endpoint in [`gateway.py`](file:///e:/IBM%20project/Module-6/src/module6/gateway.py) returning manifest metadata, total byte counts, and verification statuses.
  2. Add `POST /api/datasets/verify/{dataset_id}` allowing operators to trigger an air-gapped on-demand checksum audit.
  3. Ensure `HealthAggregator` displays Module 2's `model_hash` and `active_dataset` in normalized snapshots.

#### Phase 4: NEXORA Dashboard UI & End-to-End Assurance (Priority: Low)
- **Goal:** Give human operators real-time visual assurance of model and dataset integrity.
- **Tasks:**
  1. Update [`frontend/index.html`](file:///e:/IBM%20project/Module-6/frontend/index.html) and [`frontend/js/dashboard.js`](file:///e:/IBM%20project/Module-6/frontend/js/dashboard.js) to display the Dataset Assurance table.
  2. Surface model weights hash and dataset split tags on the Module 2 health card.
  3. Execute complete regression test run across all test suites to confirm zero regressions.

---

## 8. Verification and Compliance Attestation

This audit was performed through comprehensive code inspection, schema analysis, and live test executions within the `E:\IBM project` workspace:
1. **Live Test Results:**
   - `test_module2_adapter.py`: **16/16 tests PASSED** in 12.30s.
   - `test_dataset_foundation.py` + `test_mot17_adapter.py`: **29/29 tests PASSED** in 0.30s.
   - `test_capture_replay.py`: **19/19 tests PASSED** in 2.88s.
   - `test_health.py` + `test_gateway.py`: **34/34 tests PASSED** in 1.99s.
   - Real UnitEvent message validation: **PASSED** (`Valid: True, Errors: []`).
2. **Rule Adherence:**
   - YOLO model: **Unmodified** (no weights changed or fine-tuned).
   - Module 2 source code: **Unmodified** (zero modifications made).
   - Frozen message contracts: **Preserved 100%** (`v1/*.json` schemas unchanged).
   - Producer-consumer ownership: **Unchanged** (Module 2 produces `UnitEvent`; Module 6 integrates and assures).
   - Datasets: **Not downloaded** (air-gap requirements strictly observed).
   - Codebase changes: **Zero project code files modified** prior to user feedback.

*Report compiled and certified for Module 6 Assurance by Senior Python Integration Engineer.*


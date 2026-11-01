# Module 1: Data Acquisition and Trusted Ingestion
Hierarchical AI Research Prototype

## Purpose & Scope
Module 1 is strictly responsible for acquiring data from authorized sources, registering data sources, reading live or recorded inputs, validating incoming frames and datasets, managing timestamps, calculating SHA-256 checksums, preserving original data and sequences, maintaining metadata, and generating verifiable ingestion records (manifests).

**Strict Boundaries:**
- Module 1 does **NOT** implement object detection, tracking, YOLO models, deep learning inference, threat scoring, cross-source correlation, or risk assessment.
- All annotation files imported (e.g. MOT17, VisDrone) are validated and preserved purely as metadata/evaluation material.

---

## Architecture Overview
```
Module 1
 ├── adapters/
 │    ├── base.py              # BaseDatasetAdapter interface
 │    ├── mot17.py             # MOT17 sequence image adapter
 │    ├── mot17_labels.py      # MOT17Labels metadata & annotation adapter
 │    ├── visdrone_det.py      # VisDrone-DET paired image/annotation adapter
 │    ├── visdrone_mot.py      # VisDrone-MOT sequence & annotation adapter
 │    └── osm_pbf.py           # OpenStreetMap PBF geospatial adapter
 ├── camera.py                 # Live camera acquisition & hardware checks (OpenCV)
 ├── checksum.py               # Streaming & byte-level SHA-256 checksums
 ├── config.py                 # Environment, constants & path resolutions
 ├── main.py                   # FastAPI application & REST endpoints
 ├── replay.py                 # MP4 and sequential frame replay engine
 ├── schemas.py                # SourceEntry, SourceFrame, DatasetManifest schemas
 ├── source_health.py          # Source health tracking & JSONL logging
 ├── source_registry.py        # Authorized data source registry with purpose validation
 ├── storage.py                # Frame storage, manifest saving & rejected data handling
 └── validator.py              # Schema, dimension, format & record validator
```

---

## Dataset Directory Layout
- Raw downloaded archives are stored at: `../Datasets` (preserved untouched).
- Extracted working datasets are placed in: `data/datasets/`
  - `data/datasets/mot17_labels/`
  - `data/datasets/visdrone_det_val/`
  - `data/datasets/visdrone_mot_val/`
  - `data/datasets/mot17/` (upon approval)
  - `data/datasets/visdrone_det_train/` (upon approval)
  - `data/datasets/visdrone_mot_train/` (upon approval)
- Geospatial PBF datasets are processed directly in-place without unneeded extraction.
- Ingestion manifests are saved under: `data/manifests/<dataset_name>/manifest_<id>.json`

---

## CLI Commands (Windows PowerShell)

A unified CLI is provided via `cli.py`.

### 1. Dataset Discovery & Inventory Summary
```powershell
python cli.py inventory
```

### 2. Validate Datasets
```powershell
# Validate MOT17 Labels
python cli.py validate mot17_labels --sample 10

# Validate VisDrone-DET
python cli.py validate visdrone_det --sample 10

# Validate VisDrone-MOT
python cli.py validate visdrone_mot --sample 10

# Validate OpenStreetMap PBF
python cli.py validate osm
```

### 3. Ingest Datasets & Generate Manifests
```powershell
# Ingest MOT17 Labels
python cli.py ingest mot17_labels

# Ingest VisDrone-DET (with frame limit for testing or full)
python cli.py ingest visdrone_det --max-frames 20

# Ingest VisDrone-MOT sequences
python cli.py ingest visdrone_mot --max-frames 10

# Ingest OpenStreetMap PBF
python cli.py ingest osm
```

### 4. View Latest Manifests
```powershell
python cli.py manifest mot17_labels
python cli.py manifest visdrone_det
python cli.py manifest visdrone_mot
python cli.py manifest osm_southern_zone
```

---

## Running Automated Tests

Run the full automated test suite with pytest:
```powershell
python -m pytest -v
```

All 29 tests verify:
- Valid image decoding and corrupt/undersized image rejection
- SHA-256 checksum generation and verification
- MOT17, VisDrone-DET, and VisDrone-MOT annotation format validations
- Sequence ordering, duplicate detection, and out-of-order sequence prevention
- OpenStreetMap PBF header parsing and schema metadata extraction
- Source registry authorization and disabled source ingestion rejection
- Live integration tests against extracted dataset subsets

---

## Running the Ingestion Service

### 1. One-Command Service Startup
To start the Module 1 REST API and camera capture service on port 8001:
```powershell
python run_server.py --port 8001
```
Or via uvicorn directly:
```powershell
uvicorn src.module1.main:app --host 127.0.0.1 --port 8001
```

### 2. Standard Service Endpoints
- **Health Endpoint:** `GET http://127.0.0.1:8001/health`
- **Camera Capture UI:** `GET http://127.0.0.1:8001/`
- **Source Registry API:** `GET /sources`, `POST /sources`
- **Frame Ingestion API:** `POST /ingest/frame`
- **Replay API:** `POST /replay/start`
- **Metrics Endpoint:** `GET http://127.0.0.1:8001/metrics`
- **API Documentation:** `http://127.0.0.1:8001/docs`

# Module 1 Dataset Ingestion & Trusted Data Management Report

## 1. Executive Summary
This report documents the architectural upgrades, dataset adapters, integrity verification, and validation systems implemented for **Module 1: Data Acquisition and Trusted Ingestion**.

Module 1 is strictly confined to data acquisition, format validation, timestamp and sequence ordering, SHA-256 integrity calculation, original data preservation, source authorization, and ingestion manifest generation. It contains **no** machine learning models, object detection (YOLO), multi-object tracking, or cross-source threat analytics.

---

## 2. Dataset Inventory & Integrity Verification
Inspection and validation were conducted on all dataset archives located at `C:\Users\jessi\OneDrive\Desktop\IBM\Datasets`.

| Dataset Name | Source File | Status | Integrity Check | Uncompressed Size | Extracted Location |
|---|---|---|---|---|---|
| **MOT17** | `MOT17.zip` | Untouched ZIP | CRC32 Pass | 5.55 GB | Pending User Approval |
| **MOT17 Labels** | `MOT17Labels.zip` | Extracted | CRC32 Pass | 40.54 MB | `data/datasets/mot17_labels` |
| **VisDrone-DET (Val)** | `VisDrone2019-DET-val.zip` | Extracted | CRC32 Pass | 78.33 MB | `data/datasets/visdrone_det_val` |
| **VisDrone-DET (Train)** | `VisDrone2019-DET-train.zip` | Untouched ZIP | CRC32 Pass | 1.45 GB | Pending User Approval |
| **VisDrone-MOT (Val)** | `VisDrone2019-MOT-val.zip` | Extracted | CRC32 Pass | 1.53 GB | `data/datasets/visdrone_mot_val` |
| **VisDrone-MOT (Train)** | `VisDrone2019-MOT-train.zip` | Untouched ZIP | CRC32 Pass | 7.57 GB | Pending User Approval |
| **OSM Southern Zone** | `southern-zone-261031.osm.pbf` | Native File | Header Pass | 533.20 MB | Processed directly in-place |

---

## 3. Implemented Ingestion Architecture

### 3.1 Dataset Adapters (`src/module1/adapters/`)
All adapters implement a standardized interface (`BaseDatasetAdapter`):
- `discover()`: Scans the target directory, enumerates sequence folders, matches image-annotation pairs, and parses sequence configuration (`seqinfo.ini`).
- `validate(sample_limit)`: Checks file existence, decodability via OpenCV, dimension thresholds (min 64x64), and validates annotation lines against format specifications.
- `ingest(max_frames, verify_checksums)`: Computes streaming SHA-256 checksums, preserves frame order, stores metadata, and emits an immutable `DatasetManifest`.

### 3.2 Robust Validation
- **Images**: Validates decodability, channels, dimensions ($\ge 64\times 64$), and max file size limits.
- **MOT17 Annotations**: Validates $\ge 7$ comma-separated values (`frame_idx, track_id, bb_left, bb_top, bb_width, bb_height, conf`).
- **VisDrone-DET Annotations**: Validates $\ge 8$ comma-separated values (`bbox_left, bbox_top, bbox_width, bbox_height, score, category, truncation, occlusion`).
- **VisDrone-MOT Annotations**: Validates $\ge 10$ comma-separated values (`frame_idx, target_id, bbox_left, bbox_top, bbox_width, bbox_height, score, category, truncation, occlusion`).
- **OpenStreetMap PBF**: Reads file length and parses `OSMHeader` Protocol Buffer block without consuming hundreds of megabytes in memory.

### 3.3 Checksum & Integrity Management
- Added streaming SHA-256 file checksums (`compute_checksum` with 1 MB chunks) to prevent memory spikes on large files.
- Added byte-level verification (`verify_checksum`, `verify_file_checksum`).

### 3.4 Ingestion Manifests (`data/manifests/`)
Every ingestion run produces a persistent JSON manifest:
- `manifest_id` and `ingestion_run_id` (UUIDv4)
- `source_id`, `dataset_name`, `dataset_split`
- Ingestion timestamps (UTC ISO-8601)
- Counts: discovered, processed, accepted, rejected, images, annotations, sequences
- Complete SHA-256 dictionary mapping filenames to hashes
- Manifests are organized per dataset with a persistent `manifest_latest.json` reference.

---

## 4. Test Results
The test suite was expanded from 14 baseline tests to **29 comprehensive tests**:
- Baseline API, registry, replay, and validator tests: **14 Passed**
- New dataset adapter unit tests (synthetic fixtures, corrupt images, malformed annotations, permission rejection): **11 Passed**
- Live dataset integration tests (MOT17Labels, VisDrone-DET-Val, VisDrone-MOT-Val, OSM PBF): **4 Passed**

**Overall Result: 29 passed, 0 failed in 7.66s.**

---

## 5. Storage Design & Preservation
- Original ZIP files at `C:\Users\jessi\OneDrive\Desktop\IBM\Datasets` are never overwritten or modified.
- Extracted datasets reside exclusively in `data/datasets/`.
- Processed frames are persisted in `data/frames/<source_id>/`.
- Rejected files and failure reasons are logged under `data/rejected/`.
- Manifests are stored in `data/manifests/<dataset_key>/`.


# Offline Dataset Storage & Provenance Registry

This directory contains the offline dataset layout and integrity records for the **PS-1 Air-Gapped Hierarchical AI System**.

---

## 1. Directory Structure

```
datasets/
├── README.md           # Dataset documentation, air-gap transfer procedures, and provenance
├── manifest.json       # Machine-readable provenance and cryptographic checksum registry
├── raw/                # Manually transferred immutable raw source files (air-gapped input)
├── processed/          # Local normalized/tiled/reformatted artifacts produced offline
└── checksums/          # Checksum sidecar files and signed verification manifests
```

- **`datasets/raw/`**: Raw dataset archives manually transferred across the air-gap boundary via secure offline storage media.
- **`datasets/processed/`**: Processed or converted formats (e.g. normalized JSONL or sliced frames) for offline pipeline consumption.
- **`datasets/checksums/`**: Independent SHA-256 sidecar records (`.sha256`).
- **`datasets/manifest.json`**: Authoritative metadata registry documenting source origin, license, expected SHA-256 hash, and import status.

---

## 2. Air-Gapped Transfer & Ingestion Workflow

To comply with the PS-1 Air-Gap Mandate, Module 6 makes **no outbound network requests** at runtime to external APIs, download mirrors, or cloud buckets.

```
+-------------------------------------------------------+
|              INTERNET-CONNECTED MACHINE               |
|  1. Download public dataset archive manually          |
|  2. Calculate SHA-256 checksum                        |
|  3. Record provenance metadata in manifest.json       |
|  4. Copy archive and manifest to offline media        |
+-------------------------------------------------------+
                           │
                 [ Air-Gap Transfer ]
                           │
                           ▼
+-------------------------------------------------------+
|              AIR-GAPPED OPERATIONAL CORE              |
|  5. Mount offline media to datasets/raw/              |
|  6. Execute local SHA-256 checksum verification       |
|  7. Verify manifest validity                          |
|  8. Ingest via local Dataset Adapter                  |
|  9. Validate against Module 6 schemas & NATS pipeline |
+-------------------------------------------------------+
```

---

## 3. PS-1 Supported Data Sources vs. Local Import Status

| Dataset ID | Name | Role in PS-1 | License | Local Import Status |
|---|---|---|---|---|
| `sample_synthetic` | Synthetic Observation Dataset | Offline testing of checksum & adapter pipeline | MIT / In-house | **Imported & Verified** |
| `mot17` | MOT17 Benchmark | Pedestrian and ground vehicle tracking | CC BY-NC-SA 3.0 | *Specified Only (Pending Transfer)* |
| `visdrone` | VisDrone Dataset | Aerial drone surveillance detection/tracking | Academic | *Specified Only (Pending Transfer)* |
| `opensky` | OpenSky Network | Flight vector state vectors | ODC-By | *Specified Only (Pending Transfer)* |
| `celestrak` | CelesTrak Satellite Orbits | Satellite ephemeris & TLE propagation | Public Domain | *Specified Only (Pending Transfer)* |
| `osm_india` | OpenStreetMap India | Regional map topology & boundaries | ODbL | *Specified Only (Pending Transfer)* |

> [!IMPORTANT]
> A "Supported Source" in `manifest.json` defines a valid target format and provenance entry. It does **not** imply that the dataset has been downloaded or bundled.

---

## 4. MOT17 Dataset Adapter & Ingestion Guide

### A. Expected Local MOT17 Directory Structure
When transferred across the air gap, MOT17 should be placed in `datasets/raw/MOT17/` (or `datasets/raw/mot17/`) with the following directory structure:
```
datasets/raw/MOT17/
├── train/
│   ├── MOT17-02-DPM/
│   │   ├── seqinfo.ini
│   │   ├── gt/
│   │   │   └── gt.txt
│   │   ├── det/
│   │   │   └── det.txt
│   │   └── img1/
│   │       ├── 000001.jpg
│   │       └── ...
│   ├── MOT17-02-FRCNN/
│   └── MOT17-02-SDP/
└── test/
    ├── MOT17-01-DPM/
    │   ├── seqinfo.ini
    │   ├── det/
    │   │   └── det.txt
    │   └── img1/
    ...
```
*(Single sequence directories or directories containing sequence folders directly are also supported by `Mot17DatasetAdapter`).*

### B. Manual Placement & Air-Gap Transfer Procedure
1. **On an internet-connected machine**:
   - Manually download the MOT17 benchmark archive from the official benchmark portal (`https://motchallenge.net/data/MOT17/`).
   - Extract the archive and verify the file hierarchy.
   - Copy the extracted directory to air-gapped removable media.
2. **In the air-gapped environment**:
   - Copy the MOT17 directory into `datasets/raw/MOT17/`.
   - Update `datasets/manifest.json` with the local path, file count, total size, and calculated SHA-256 hash.

### C. Checksum & Integrity Verification
Run cryptographic verification using Module 6 checksum tools:
```python
from module6 import Mot17DatasetAdapter, calculate_dataset_checksums

# Calculate directory-level composite SHA-256
checksum_meta = calculate_dataset_checksums("datasets/raw/MOT17")
print("Composite SHA-256:", checksum_meta["sha256"])

# Verify adapter integrity
adapter = Mot17DatasetAdapter(local_path="datasets/raw/MOT17")
is_valid, msg = adapter.verify_integrity()
print("Integrity check:", is_valid, msg)
```

### D. Adapter Usage
```python
from module6 import Mot17DatasetAdapter, create_dataset_adapter

# 1. Instantiate adapter directly
adapter = Mot17DatasetAdapter(local_path="datasets/raw/MOT17")

# Or via factory function:
# adapter = create_dataset_adapter("mot17", "datasets/raw/MOT17")

# 2. Inspect structure and discover sequences
is_valid, issues = adapter.detect_structure()
print("Sequences:", adapter.list_sequence_names())

# 3. Iterate raw tracking records and standardize
for raw_record in adapter.iter_records():
    std_record = adapter.to_internal_representation(raw_record)
    is_valid, errors = adapter.validate_record(std_record)
    # Process standardized record...
```

### E. Offline Demonstration Command
Run the offline adapter demonstration:
```bash
.venv\Scripts\python scripts/demo_mot17_adapter.py
```
*(If real MOT17 is not yet placed in `datasets/raw/MOT17`, the demo automatically falls back to `fixtures/datasets/mot17_synthetic` and clearly reports synthetic status).*

### F. Explicit Prohibition of Automatic Downloads
> [!CAUTION]
> **NO AUTOMATIC DOWNLOADS**: In strict compliance with the air-gap security mandate, Module 6 contains **no automatic download scripts, web scrapers, or network fetching routines**. Missing datasets will never trigger outbound network connections. If MOT17 is absent, adapters fail gracefully or use local synthetic test fixtures.

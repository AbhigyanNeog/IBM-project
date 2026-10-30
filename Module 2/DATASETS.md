# Module 2 — Dataset Setup & Directory Structure Guide

This guide describes how team members can download and set up the external benchmark datasets for **Module 2 (Unit AI)**.

> **Important Note:** Large multi-gigabyte datasets (`VisDrone`, `MOT17`, `OpenStreetMap`) are intentionally excluded from git version control via `.gitignore` to comply with GitHub's repository limits. Follow the exact folder structure below so that the automated pipelines, evaluation suites, and training scripts run without modification.

---

## 1. Directory Tree Structure

Place downloaded datasets into the `data/` folder inside `Module 2`:

```text
Module 2/
├── data/
│   ├── tabletop_lab_scene.jpg         <-- Included in git (test photo)
│   ├── test.jpg                       <-- Included in git (test photo)
│   ├── annotations/                   <-- Included in git (ground truth replay)
│   ├── streams/                       <-- Included in git (deterministic replay streams)
│   │
│   ├── visdrone/                      <-- [GITIGNORED: Download & place here]
│   │   ├── det/
│   │   │   ├── train/
│   │   │   │   └── VisDrone2019-DET-train/
│   │   │   │       └── VisDrone2019-DET-train/
│   │   │   │           ├── images/
│   │   │   │           └── annotations/
│   │   │   └── val/
│   │   │       └── VisDrone2019-DET-val/
│   │   │           └── VisDrone2019-DET-val/
│   │   │               ├── images/
│   │   │               └── annotations/
│   │   └── mot/
│   │       ├── train/
│   │       │   └── VisDrone2019-MOT-train/
│   │       │       └── VisDrone2019-MOT-train/
│   │       │           ├── sequences/
│   │       │           └── annotations/
│   │       └── val/
│   │           └── VisDrone2019-MOT-val/
│   │               └── VisDrone2019-MOT-val/
│   │                   ├── sequences/
│   │                   └── annotations/
│   │
│   ├── mot17/                         <-- [GITIGNORED: Download & place here]
│   │   └── MOT17/
│   │       └── MOT17/
│   │           ├── train/             <-- MOT17-02, MOT17-04, MOT17-09, etc.
│   │           └── test/              <-- MOT17 test sequences
│   │
│   └── openstreetmap/                 <-- [GITIGNORED: Download & place here]
│       └── southern-zone-261028.osm.pbf
```

---

## 2. Dataset Download Links & Instructions

### A. VisDrone 2019 (DET & MOT)
* **Official URL:** [http://aiskyeye.com/](http://aiskyeye.com/) or GitHub: [VisDrone/VisDrone-Dataset](https://github.com/VisDrone/VisDrone-Dataset)
* **Downloads:**
  1. `VisDrone2019-DET-train.zip` and `VisDrone2019-DET-val.zip`
  2. `VisDrone2019-MOT-train.zip` and `VisDrone2019-MOT-val.zip`
* **Setup:** Extract the archives under `data/visdrone/det/` and `data/visdrone/mot/` as shown above.
* **YOLO Format Conversion:** Run the automated conversion tool:
  ```bash
  python convert_visdrone.py --train-samples 30 --val-samples 15
  ```

### B. MOT17 (Multiple Object Tracking Benchmark)
* **Official URL:** [https://motchallenge.net/data/MOT17/](https://motchallenge.net/data/MOT17/)
* **Downloads:** `MOT17.zip` (~5.5 GB)
* **Setup:** Extract under `data/mot17/`. Sequences will be in `data/mot17/MOT17/MOT17/train/` (e.g. `MOT17-09-FRCNN/img1/*.jpg`).

### C. OpenStreetMap (OSM)
* **Source:** Geofabrik or BBBike Extracts ([https://download.geofabrik.de/](https://download.geofabrik.de/))
* **Setup:** Place `.osm.pbf` file under `data/openstreetmap/`.

---

## 3. Quick Verification
To verify your dataset setup and run the complete test suite:
```bash
pytest tests/ -v
```
All 22 unit, contract, schema, and API tests will run and pass offline.

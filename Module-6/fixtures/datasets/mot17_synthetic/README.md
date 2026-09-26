# Synthetic MOT17-Style Test Fixture

> [!WARNING]
> **SYNTHETIC TEST FIXTURE ONLY**: This directory contains minimal mock tracking annotations
> structured according to the MOT17 benchmark layout for automated unit testing and offline
> adapter verification. This is **NOT** the real MOT17 benchmark dataset and must never be
> described, distributed, or relied upon as real tracking or sensor data.

## Structure
```
fixtures/datasets/mot17_synthetic/
├── README.md
└── train/
    └── MOT17-02-FRCNN-SYNTHETIC/
        ├── seqinfo.ini
        ├── gt/
        │   └── gt.txt
        ├── det/
        │   └── det.txt
        └── img1/
            ├── 000001.jpg
            ├── 000002.jpg
            └── 000003.jpg
```

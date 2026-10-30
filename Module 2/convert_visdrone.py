"""
VisDrone DET to YOLO format converter.

Converts VisDrone bounding box annotations:
  <bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>
Into YOLO normalized format:
  <class_id> <x_center> <y_center> <width> <height>

Also generates YOLO dataset configuration YAML (visdrone_det.yaml).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import cv2
import yaml

BASE_DIR = Path(__file__).resolve().parent
VISDRONE_ROOT = BASE_DIR / "data" / "visdrone" / "det"
YOLO_VISDRONE_ROOT = BASE_DIR / "data" / "visdrone_yolo"

VISDRONE_CLASSES = [
    "pedestrian",
    "people",
    "bicycle",
    "car",
    "van",
    "truck",
    "tricycle",
    "awning-tricycle",
    "bus",
    "motor",
]


def convert_split(
    raw_images_dir: Path,
    raw_annotations_dir: Path,
    out_images_dir: Path,
    out_labels_dir: Path,
    max_samples: int = 50,
) -> int:
    out_images_dir.mkdir(parents=True, exist_ok=True)
    out_labels_dir.mkdir(parents=True, exist_ok=True)

    img_files = sorted(list(raw_images_dir.glob("*.jpg")) + list(raw_images_dir.glob("*.png")))
    if max_samples:
        img_files = img_files[:max_samples]

    converted_count = 0
    for img_p in img_files:
        stem = img_p.stem
        ann_p = raw_annotations_dir / f"{stem}.txt"
        if not ann_p.exists():
            continue

        # Read image to obtain dimensions
        img = cv2.imread(str(img_p))
        if img is None:
            continue
        h, w = img.shape[:2]

        yolo_lines = []
        with ann_p.open("r", encoding="utf-8") as f:
            for line in f:
                parts = [p.strip() for p in line.split(",") if p.strip()]
                if len(parts) < 6:
                    continue
                try:
                    bbox_left = float(parts[0])
                    bbox_top = float(parts[1])
                    bbox_width = float(parts[2])
                    bbox_height = float(parts[3])
                    score = int(parts[4])
                    category = int(parts[5])

                    # Ignore category 0 (ignored regions) and category 11 (others)
                    # score 0 indicates ignored region in VisDrone evaluation
                    if score == 0 or category < 1 or category > 10:
                        continue

                    # Map category 1..10 to 0..9
                    cls_id = category - 1

                    # Compute normalized center coordinates and dimensions
                    cx = max(0.0, min(1.0, (bbox_left + bbox_width / 2.0) / w))
                    cy = max(0.0, min(1.0, (bbox_top + bbox_height / 2.0) / h))
                    nw = max(0.0, min(1.0, bbox_width / w))
                    nh = max(0.0, min(1.0, bbox_height / h))

                    if nw > 0 and nh > 0:
                        yolo_lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {nw:.6f} {nh:.6f}")
                except Exception:
                    continue

        # Save symlink or copy image
        out_img_p = out_images_dir / img_p.name
        if not out_img_p.exists():
            cv2.imwrite(str(out_img_p), img)

        out_label_p = out_labels_dir / f"{stem}.txt"
        out_label_p.write_text("\n".join(yolo_lines) + "\n", encoding="utf-8")
        converted_count += 1

    return converted_count


def generate_yaml_config(output_yaml_path: Path, dataset_root: Path) -> None:
    config = {
        "path": str(dataset_root.resolve()),
        "train": "images/train",
        "val": "images/val",
        "names": {i: name for i, name in enumerate(VISDRONE_CLASSES)},
    }
    output_yaml_path.write_text(yaml.dump(config, sort_keys=False), encoding="utf-8")
    print(f"Dataset config YAML written to: {output_yaml_path}")


def prepare_visdrone_dataset(
    max_train_samples: int = 30,
    max_val_samples: int = 15,
    dest_dir: Optional[Path] = None,
) -> Path:
    dest_dir = dest_dir or YOLO_VISDRONE_ROOT
    train_raw_img = VISDRONE_ROOT / "train" / "VisDrone2019-DET-train" / "VisDrone2019-DET-train" / "images"
    train_raw_ann = VISDRONE_ROOT / "train" / "VisDrone2019-DET-train" / "VisDrone2019-DET-train" / "annotations"

    val_raw_img = VISDRONE_ROOT / "val" / "VisDrone2019-DET-val" / "VisDrone2019-DET-val" / "images"
    val_raw_ann = VISDRONE_ROOT / "val" / "VisDrone2019-DET-val" / "VisDrone2019-DET-val" / "annotations"

    print("Converting VisDrone DET annotations to YOLO format...")
    n_train = convert_split(
        train_raw_img, train_raw_ann,
        dest_dir / "images" / "train",
        dest_dir / "labels" / "train",
        max_samples=max_train_samples,
    )
    print(f"Converted {n_train} training samples.")

    n_val = convert_split(
        val_raw_img, val_raw_ann,
        dest_dir / "images" / "val",
        dest_dir / "labels" / "val",
        max_samples=max_val_samples,
    )
    print(f"Converted {n_val} validation samples.")

    yaml_path = dest_dir / "visdrone_det.yaml"
    generate_yaml_config(yaml_path, dest_dir)
    return yaml_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert VisDrone DET to YOLO format")
    parser.add_argument("--train-samples", type=int, default=30, help="Max train samples")
    parser.add_argument("--val-samples", type=int, default=15, help="Max val samples")
    args = parser.parse_args()

    prepare_visdrone_dataset(args.train_samples, args.val_samples)


"""
Fine-tuning pipeline for YOLOv8 on VisDrone DET dataset.

Configurable training script supporting:
- Pretrained weights transfer (yolov8n.pt)
- Custom dataset configuration YAML
- Epochs, batch size, image resolution, and compute device selection
- Automatic checkpoint export and training summary generation
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from ultralytics import YOLO

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_YAML = BASE_DIR / "data" / "visdrone_yolo" / "visdrone_det.yaml"
RUNS_DIR = BASE_DIR / "runs" / "visdrone_finetune"


def train_visdrone(
    weights: str = "yolov8n.pt",
    data_yaml: Optional[Path | str] = None,
    epochs: int = 1,
    batch_size: int = 4,
    imgsz: int = 320,
    device: str = "cpu",
    project: Optional[Path | str] = None,
    name: str = "visdrone_yolov8n",
) -> dict:
    data_yaml = Path(data_yaml) if data_yaml else DEFAULT_DATA_YAML
    if not data_yaml.exists():
        raise FileNotFoundError(
            f"Dataset config {data_yaml} not found. Run 'python convert_visdrone.py' first."
        )

    project_dir = Path(project) if project else RUNS_DIR
    project_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 65)
    print(" INITIATING YOLOv8 FINE-TUNING EXPERIMENT (VISDRONE DET)")
    print(f" Base Weights:   {weights}")
    print(f" Dataset YAML:   {data_yaml}")
    print(f" Epochs:         {epochs} | Batch: {batch_size} | ImgSz: {imgsz}")
    print(f" Compute Device: {device}")
    print(f" Output Project: {project_dir / name}")
    print("=" * 65)

    model = YOLO(weights)

    t0 = time.time()
    results = model.train(
        data=str(data_yaml),
        epochs=epochs,
        batch=batch_size,
        imgsz=imgsz,
        device=device,
        project=str(project_dir),
        name=name,
        exist_ok=True,
        verbose=True,
        plots=True,
        workers=0,  # avoid multiprocessing issues on Windows
    )
    training_time_sec = round(time.time() - t0, 2)

    save_dir = Path(results.save_dir) if hasattr(results, "save_dir") else (project_dir / name)
    best_weights = save_dir / "weights" / "best.pt"
    last_weights = save_dir / "weights" / "last.pt"

    summary = {
        "status": "completed",
        "epochs": epochs,
        "batch_size": batch_size,
        "imgsz": imgsz,
        "device": device,
        "training_time_seconds": training_time_sec,
        "checkpoint_dir": str(save_dir),
        "best_weights": str(best_weights) if best_weights.exists() else str(last_weights),
        "last_weights": str(last_weights) if last_weights.exists() else None,
    }

    summary_file = save_dir / "training_summary.json"
    summary_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nFine-tuning completed in {training_time_sec}s! Checkpoints saved to {save_dir}")
    return summary


def main():
    parser = argparse.ArgumentParser(description="Fine-tune YOLOv8 on VisDrone DET")
    parser.add_argument("--weights", default="yolov8n.pt", help="Initial weights")
    parser.add_argument("--data", default=str(DEFAULT_DATA_YAML), help="Path to visdrone_det.yaml")
    parser.add_argument("--epochs", type=int, default=1, help="Number of training epochs")
    parser.add_argument("--batch-size", type=int, default=4, help="Batch size")
    parser.add_argument("--imgsz", type=int, default=320, help="Input image dimension")
    parser.add_argument("--device", default="cpu", help="Compute device ('cpu' or 'cuda')")
    parser.add_argument("--project", default=str(RUNS_DIR), help="Save project directory")
    parser.add_argument("--name", default="visdrone_quick_exp", help="Run experiment name")
    args = parser.parse_args()

    train_visdrone(
        weights=args.weights,
        data_yaml=args.data,
        epochs=args.epochs,
        batch_size=args.batch_size,
        imgsz=args.imgsz,
        device=args.device,
        project=args.project,
        name=args.name,
    )


if __name__ == "__main__":
    main()


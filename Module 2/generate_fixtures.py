"""
Fixture Generator for Module 2 (Unit AI).

Generates deterministic, repeatable test datasets and SourceFrame streams without
needing an upstream Module 1 or physical camera hardware.

Includes:
1. 'tabletop_demo': A realistic controlled room tabletop scene with permitted classes
   (bottle, box, bag, chair) and ground truth annotations for precision/recall evaluation.
2. 'robustness_suite': Stress-test sequence injecting:
   - Variable illumination / low light
   - Partial occlusion
   - Camera motion jitter
   - Sequence frame loss (dropped frames)
   - Unauthorized frame injection (to test strict security rejection)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

from schemas import SourceFrame, wrap, now_iso, new_id

BASE_DIR = Path(__file__).resolve().parent
FRAMES_DIR = BASE_DIR / "data" / "frames"
STREAMS_DIR = BASE_DIR / "data" / "streams"
ANNOTATIONS_DIR = BASE_DIR / "data" / "annotations"


def sha256_of_bytes(data: bytes) -> str:
    h = hashlib.sha256()
    h.update(data)
    return f"sha256:{h.hexdigest()}"


def draw_bottle(img: np.ndarray, x: int, y: int, w: int, h: int, color=(200, 140, 50)):
    # Body
    body_h = int(h * 0.75)
    neck_h = h - body_h
    neck_w = int(w * 0.35)
    neck_x = x + (w - neck_w) // 2

    cv2.rectangle(img, (x, y + neck_h), (x + w, y + h), color, -1)
    cv2.rectangle(img, (x, y + neck_h), (x + w, y + h), (50, 50, 50), 2)
    # Neck & Cap
    cv2.rectangle(img, (neck_x, y), (neck_x + neck_w, y + neck_h), (180, 180, 180), -1)
    cv2.rectangle(img, (neck_x - 2, y), (neck_x + neck_w + 2, y + 8), (0, 0, 200), -1)


def draw_box(img: np.ndarray, x: int, y: int, w: int, h: int, color=(70, 130, 180)):
    # Cardboard / box appearance
    cv2.rectangle(img, (x, y), (x + w, y + h), color, -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), (30, 70, 120), 2)
    # Tape line across center
    cv2.line(img, (x, y + h // 2), (x + w, y + h // 2), (100, 160, 220), 3)


def draw_chair(img: np.ndarray, x: int, y: int, w: int, h: int, color=(60, 60, 60)):
    # Chair back and seat
    seat_y = y + int(h * 0.5)
    cv2.rectangle(img, (x + int(w * 0.1), y), (x + int(w * 0.9), seat_y), color, -1)
    cv2.rectangle(img, (x, seat_y), (x + w, seat_y + int(h * 0.15)), (90, 90, 90), -1)
    # Legs
    cv2.line(img, (x + 5, seat_y + int(h * 0.15)), (x + 5, y + h), (30, 30, 30), 4)
    cv2.line(img, (x + w - 5, seat_y + int(h * 0.15)), (x + w - 5, y + h), (30, 30, 30), 4)


def draw_bag(img: np.ndarray, x: int, y: int, w: int, h: int, color=(140, 70, 70)):
    # Backpack appearance
    cv2.ellipse(img, (x + w // 2, y + h // 2), (w // 2, h // 2), 0, 0, 360, color, -1)
    cv2.ellipse(img, (x + w // 2, y + h // 2), (w // 2, h // 2), 0, 0, 360, (50, 20, 20), 2)
    cv2.arcLength(np.array([[x, y]]), True)
    # Handle / strap
    cv2.ellipse(img, (x + w // 2, y + 10), (w // 4, 15), 0, 180, 360, (30, 30, 30), 3)


def generate_tabletop_replay(source_id: str = "tabletop-demo", num_frames: int = 60, run_id: str = "run-fixture-tabletop") -> Tuple[Path, Path]:
    """
    Creates a high-fidelity tabletop test sequence using animated motion and objects
    along with ground truth annotations.
    """
    frames_dir = FRAMES_DIR / source_id
    frames_dir.mkdir(parents=True, exist_ok=True)
    STREAMS_DIR.mkdir(parents=True, exist_ok=True)
    ANNOTATIONS_DIR.mkdir(parents=True, exist_ok=True)

    stream_file = STREAMS_DIR / f"{source_id}.jsonl"
    anno_file = ANNOTATIONS_DIR / f"{source_id}.json"

    width, height = 640, 480
    ground_truth: Dict[int, List[dict]] = {}

    with stream_file.open("w") as out:
        for seq in range(num_frames):
            # Create room / tabletop background
            img = np.ones((height, width, 3), dtype=np.uint8) * 230
            # Floor / wall horizon
            img[280:, :] = (175, 195, 205)  # Wooden / office tabletop
            cv2.line(img, (0, 280), (width, 280), (120, 130, 140), 2)

            frame_annotations = []

            # 1. Stationary chair in background
            chair_x, chair_y, chair_w, chair_h = 440, 140, 120, 220
            draw_chair(img, chair_x, chair_y, chair_w, chair_h)
            frame_annotations.append({
                "class": "chair",
                "x": round(chair_x / width, 4),
                "y": round(chair_y / height, 4),
                "width": round(chair_w / width, 4),
                "height": round(chair_h / height, 4),
            })

            # 2. Backpack placed near chair
            bag_x, bag_y, bag_w, bag_h = 470, 240, 75, 95
            draw_bag(img, bag_x, bag_y, bag_w, bag_h)
            frame_annotations.append({
                "class": "bag",
                "x": round(bag_x / width, 4),
                "y": round(bag_y / height, 4),
                "width": round(bag_w / width, 4),
                "height": round(bag_h / height, 4),
            })

            # 3. Cardboard box on table
            box_x, box_y, box_w, box_h = 240, 290, 110, 80
            draw_box(img, box_x, box_y, box_w, box_h)
            frame_annotations.append({
                "class": "box",
                "x": round(box_x / width, 4),
                "y": round(box_y / height, 4),
                "width": round(box_w / width, 4),
                "height": round(box_h / height, 4),
            })

            # 4. Moving water bottle across the tabletop (simulating activity)
            bottle_x = int(60 + seq * 4.5)
            bottle_y = int(300 + math.sin(seq * 0.2) * 6)
            bottle_w, bottle_h = 40, 95
            draw_bottle(img, bottle_x, bottle_y, bottle_w, bottle_h)
            frame_annotations.append({
                "class": "bottle",
                "x": round(bottle_x / width, 4),
                "y": round(bottle_y / height, 4),
                "width": round(bottle_w / width, 4),
                "height": round(bottle_h / height, 4),
            })

            ground_truth[seq] = frame_annotations

            # Save frame JPEG
            frame_path = frames_dir / f"{seq:06d}.jpg"
            cv2.imwrite(str(frame_path), img)

            checksum = sha256_of_bytes(frame_path.read_bytes())
            now_str = now_iso()

            payload = SourceFrame(
                event_id=new_id(),
                source_id=source_id,
                captured_at=now_str,
                received_at=now_str,
                frame_ref=str(frame_path),
                sequence=seq,
                checksum=checksum,
                authorization_status="authorized",
            )
            env = wrap(payload, message_type="SourceFrame", run_id=run_id, producer="module1-fixture-replay")
            out.write(env.model_dump_json() + "\n")

    anno_file.write_text(json.dumps(ground_truth, indent=2))
    print(f"Generated {num_frames} frames for {source_id} -> {stream_file} (annotations: {anno_file})")
    return stream_file, anno_file


def generate_robustness_replay(source_id: str = "robustness-suite", num_frames: int = 50, run_id: str = "run-fixture-robustness") -> Tuple[Path, Path]:
    """
    Generates a stress-test fixture with low light, occlusion, camera jitter,
    dropped frames, and 1 unauthorized frame.
    """
    frames_dir = FRAMES_DIR / source_id
    frames_dir.mkdir(parents=True, exist_ok=True)
    STREAMS_DIR.mkdir(parents=True, exist_ok=True)
    ANNOTATIONS_DIR.mkdir(parents=True, exist_ok=True)

    stream_file = STREAMS_DIR / f"{source_id}.jsonl"
    anno_file = ANNOTATIONS_DIR / f"{source_id}.json"

    width, height = 640, 480
    ground_truth: Dict[int, List[dict]] = {}

    with stream_file.open("w") as out:
        for seq in range(num_frames):
            # Dropped frames simulation (frames 35 and 36 skipped)
            if seq in (35, 36):
                continue

            img = np.ones((height, width, 3), dtype=np.uint8) * 220
            img[280:, :] = (160, 185, 200)

            # Draw a bottle moving
            bx = int(80 + seq * 8)
            by = 310
            bw, bh = 45, 100
            draw_bottle(img, bx, by, bw, bh)

            # Draw a chair
            draw_chair(img, 450, 160, 130, 200)

            # Ground truth
            ground_truth[seq] = [
                {"class": "bottle", "x": round(bx / width, 4), "y": round(by / height, 4), "width": round(bw / width, 4), "height": round(bh / height, 4)},
                {"class": "chair", "x": round(450 / width, 4), "y": round(160 / height, 4), "width": round(130 / width, 4), "height": round(200 / height, 4)},
            ]

            # Injected failure 1: Low Light (frames 10 to 19)
            if 10 <= seq <= 19:
                img = (img * 0.45).astype(np.uint8)  # 55% darker

            # Injected failure 2: Partial Occlusion (frames 22 to 28)
            if 22 <= seq <= 28:
                cv2.rectangle(img, (bx + 15, by - 10), (bx + bw + 20, by + bh + 10), (20, 20, 20), -1)

            # Injected failure 3: Camera Motion Jitter (frames 40 to 45)
            if 40 <= seq <= 45:
                shift_x = int(math.sin(seq * 2.0) * 18)
                shift_y = int(math.cos(seq * 2.0) * 12)
                M = np.float32([[1, 0, shift_x], [0, 1, shift_y]])
                img = cv2.warpAffine(img, M, (width, height), borderValue=(200, 200, 200))

            frame_path = frames_dir / f"{seq:06d}.jpg"
            cv2.imwrite(str(frame_path), img)

            checksum = sha256_of_bytes(frame_path.read_bytes())
            now_str = now_iso()

            # Injected failure 4: Unauthorized frame at seq 48 to test security boundary
            auth_status = "unauthorized" if seq == 48 else "authorized"

            payload = SourceFrame(
                event_id=new_id(),
                source_id=source_id,
                captured_at=now_str,
                received_at=now_str,
                frame_ref=str(frame_path),
                sequence=seq,
                checksum=checksum,
                authorization_status=auth_status,
            )
            env = wrap(payload, message_type="SourceFrame", run_id=run_id, producer="module1-fixture-robustness")
            out.write(env.model_dump_json() + "\n")

    anno_file.write_text(json.dumps(ground_truth, indent=2))
    print(f"Generated robustness suite for {source_id} -> {stream_file}")
    return stream_file, anno_file


def generate_real_tabletop_replay(source_id: str = "cam-tabletop-photo", num_frames: int = 30, run_id: str = "run-photo-tabletop") -> Tuple[Path, Path]:
    """
    Creates a replay stream from the realistic generated photo data/tabletop_lab_scene.jpg
    with micro-motion to test real YOLOv8 inference and tracking.
    """
    sample_img_path = BASE_DIR / "data" / "tabletop_lab_scene.jpg"
    if not sample_img_path.exists():
        return generate_tabletop_replay(source_id, num_frames, run_id)

    frames_dir = FRAMES_DIR / source_id
    frames_dir.mkdir(parents=True, exist_ok=True)
    STREAMS_DIR.mkdir(parents=True, exist_ok=True)
    ANNOTATIONS_DIR.mkdir(parents=True, exist_ok=True)

    stream_file = STREAMS_DIR / f"{source_id}.jsonl"
    anno_file = ANNOTATIONS_DIR / f"{source_id}.json"

    base_img = cv2.imread(str(sample_img_path))
    h, w = base_img.shape[:2]

    # Real detections on tabletop_lab_scene.jpg
    # Bottle at [0.168, 0.470, 0.121, 0.377], Bag at [0.623, 0.361, 0.208, 0.420], Chair at [0.625, 0.320, 0.261, 0.674]
    ground_truth: Dict[int, List[dict]] = {}

    with stream_file.open("w") as out:
        for seq in range(num_frames):
            # Subtle camera drift simulation
            dx = int(math.sin(seq * 0.1) * 3)
            dy = int(math.cos(seq * 0.1) * 2)
            M = np.float32([[1, 0, dx], [0, 1, dy]])
            shifted = cv2.warpAffine(base_img, M, (w, h), borderMode=cv2.BORDER_REFLECT)

            frame_path = frames_dir / f"{seq:06d}.jpg"
            cv2.imwrite(str(frame_path), shifted)

            checksum = sha256_of_bytes(frame_path.read_bytes())
            now_str = now_iso()

            ground_truth[seq] = [
                {"class": "bottle", "x": 0.168, "y": 0.470, "width": 0.121, "height": 0.377},
                {"class": "bag", "x": 0.623, "y": 0.361, "width": 0.208, "height": 0.420},
                {"class": "chair", "x": 0.625, "y": 0.320, "width": 0.261, "height": 0.674},
            ]

            payload = SourceFrame(
                event_id=new_id(),
                source_id=source_id,
                captured_at=now_str,
                received_at=now_str,
                frame_ref=str(frame_path),
                sequence=seq,
                checksum=checksum,
                authorization_status="authorized",
            )
            env = wrap(payload, message_type="SourceFrame", run_id=run_id, producer="module1-real-photo-replay")
            out.write(env.model_dump_json() + "\n")

    anno_file.write_text(json.dumps(ground_truth, indent=2))
    print(f"Generated real photo replay {source_id} -> {stream_file}")
    return stream_file, anno_file


def main():
    parser = argparse.ArgumentParser(description="Generate deterministic test fixtures for Module 2.")
    parser.add_argument("--all", action="store_true", help="Generate all fixtures (tabletop, robustness, photo)")
    parser.add_argument("--tabletop", action="store_true", help="Generate synthetic tabletop sequence")
    parser.add_argument("--robustness", action="store_true", help="Generate robustness stress-test sequence")
    parser.add_argument("--photo", action="store_true", help="Generate real photo stream sequence")
    args = parser.parse_args()

    if args.all or not (args.tabletop or args.robustness or args.photo):
        generate_tabletop_replay()
        generate_robustness_replay()
        generate_real_tabletop_replay()
    else:
        if args.tabletop:
            generate_tabletop_replay()
        if args.robustness:
            generate_robustness_replay()
        if args.photo:
            generate_real_tabletop_replay()


if __name__ == "__main__":
    main()

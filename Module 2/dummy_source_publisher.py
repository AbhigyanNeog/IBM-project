"""
Stands in for Module 1 so you never have to wait on it.

Reads frames from a video file, a folder of images, or (if you have a camera
attached) your own webcam, and emits SourceFrame envelopes exactly matching
the frozen contract. Frames are saved to disk and referenced by frame_ref, so
your detector reads real images, not fake ones.

Usage:
    python dummy_source_publisher.py --video sample_clip.mp4 --source-id cam-1
    python dummy_source_publisher.py --images ./some_folder --source-id cam-2
    python dummy_source_publisher.py --webcam 0 --source-id cam-1 --max-frames 150

Output:
    data/streams/<source_id>.jsonl   <- one SourceFrame envelope per line
    data/frames/<source_id>/*.jpg    <- the actual frame images
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Iterator

import cv2

from schemas import SourceFrame, wrap, now_iso, new_id

FRAMES_DIR = Path("data/frames")
STREAMS_DIR = Path("data/streams")


def sha256_of_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return f"sha256:{h.hexdigest()}"


def frames_from_video(path: str) -> Iterator["cv2.Mat"]:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise FileNotFoundError(f"Could not open video: {path}")
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        yield frame
    cap.release()


def frames_from_webcam(index: int, max_frames: int) -> Iterator["cv2.Mat"]:
    cap = cv2.VideoCapture(index)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open webcam index {index}")
    count = 0
    while count < max_frames:
        ok, frame = cap.read()
        if not ok:
            break
        yield frame
        count += 1
    cap.release()


def frames_from_images(folder: str) -> Iterator["cv2.Mat"]:
    paths = sorted(
        p for p in Path(folder).iterdir()
        if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )
    if not paths:
        raise FileNotFoundError(f"No images found in {folder}")
    for p in paths:
        frame = cv2.imread(str(p))
        if frame is not None:
            yield frame


def publish(frames: Iterator, source_id: str, run_id: str, fps_limit: float | None,
            mark_replayed: bool) -> None:
    out_frames_dir = FRAMES_DIR / source_id
    out_frames_dir.mkdir(parents=True, exist_ok=True)
    stream_path = STREAMS_DIR / f"{source_id}.jsonl"
    STREAMS_DIR.mkdir(parents=True, exist_ok=True)

    sequence = 0
    with stream_path.open("w") as out:
        for frame in frames:
            captured_at = now_iso()
            frame_path = out_frames_dir / f"{sequence:06d}.jpg"
            cv2.imwrite(str(frame_path), frame)
            checksum = sha256_of_file(frame_path)
            received_at = now_iso()

            payload = SourceFrame(
                event_id=new_id(),
                source_id=source_id,
                captured_at=captured_at,
                received_at=received_at,
                frame_ref=str(frame_path),
                sequence=sequence,
                checksum=checksum,
                authorization_status="authorized",
            )
            envelope = wrap(
                payload, message_type="SourceFrame", run_id=run_id,
                producer="module1-dummy" + ("-replay" if mark_replayed else ""),
            )
            out.write(envelope.model_dump_json() + "\n")
            sequence += 1

            if fps_limit:
                time.sleep(1.0 / fps_limit)

    print(f"Wrote {sequence} SourceFrame messages to {stream_path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--video", help="Path to a recorded clip (treated as a replay fixture)")
    src.add_argument("--images", help="Folder of still images (treated as a replay fixture)")
    src.add_argument("--webcam", type=int, help="Webcam device index (treated as live)")
    ap.add_argument("--source-id", required=True)
    ap.add_argument("--run-id", default=new_id())
    ap.add_argument("--fps-limit", type=float, default=None,
                     help="Sleep between frames to simulate 1-5 fps capture")
    ap.add_argument("--max-frames", type=int, default=300, help="Webcam only")
    args = ap.parse_args()

    if args.video:
        frames = frames_from_video(args.video)
        replayed = True
    elif args.images:
        frames = frames_from_images(args.images)
        replayed = True
    else:
        frames = frames_from_webcam(args.webcam, args.max_frames)
        replayed = False

    publish(frames, args.source_id, args.run_id, args.fps_limit, replayed)


if __name__ == "__main__":
    main()

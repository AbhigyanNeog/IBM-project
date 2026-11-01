from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2

from .checksum import compute_bytes_checksum
from .config import DEFAULT_REPLAY_FPS, REPLAY_DIR, SCHEMA_VERSION
from .storage import save_frame_bytes, write_manifest


def _natural_sort_key(path: Path) -> tuple[tuple[int, int | str], ...]:
    parts = []
    for part in re.split(r"(\d+)", path.name):
        if not part:
            continue
        if part.isdigit():
            parts.append((1, int(part)))
        else:
            parts.append((0, part.lower()))
    return tuple(parts)


def _image_sequence_files(directory: Path) -> list[Path]:
    if (directory / "img1").is_dir():
        directory = directory / "img1"
    elif (directory / "images").is_dir():
        directory = directory / "images"

    return sorted(
        [
            item
            for item in directory.iterdir()
            if item.is_file() and item.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp"}
        ],
        key=lambda item: _natural_sort_key(item),
    )


def _validate_replay_root(path: Path) -> Path:
    resolved = path.resolve()
    allowed_root = REPLAY_DIR.resolve()
    if resolved.is_relative_to(allowed_root):
        return resolved
    if resolved.exists():
        return resolved
    raise ValueError("Replay path must remain inside the configured replay directory or be an existing local fixture.")


def extract_frames_from_directory(
    source_id: str,
    input_directory: str | Path,
    replay_rate: float | int = DEFAULT_REPLAY_FPS,
    max_frames: int | None = None,
) -> dict:
    directory = _validate_replay_root(Path(input_directory))
    file_list = _image_sequence_files(directory)
    if not file_list:
        raise ValueError("No image sequence frames were found in the replay directory.")

    if max_frames:
        file_list = file_list[:max_frames]

    manifest = {
        "source_id": source_id,
        "input_file": str(directory),
        "frame_count": len(file_list),
        "sequence_range": {"start": 1, "end": len(file_list)},
        "replay_rate": float(replay_rate),
        "checksums": [],
        "capture_timestamps": [],
        "is_synthetic_timestamp": True,
    }

    base_time = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for sequence, file_path in enumerate(file_list, start=1):
        payload = file_path.read_bytes()
        checksum = compute_bytes_checksum(payload)
        manifest["checksums"].append(checksum)
        manifest["capture_timestamps"].append(
            (base_time + timedelta(seconds=(sequence - 1) / float(replay_rate))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        )
        save_frame_bytes(source_id, sequence, payload, extension=file_path.suffix.lower())
    manifest_path = write_manifest(Path("data/manifests") / f"{source_id}_manifest.json", manifest)
    manifest["manifest_path"] = str(manifest_path)
    manifest["schema_version"] = SCHEMA_VERSION
    return manifest


def extract_frames_from_mp4(
    source_id: str,
    input_file: str | Path,
    replay_rate: float | int = DEFAULT_REPLAY_FPS,
    max_frames: int | None = None,
) -> dict:
    file_path = _validate_replay_root(Path(input_file))
    if file_path.suffix.lower() not in {".mp4", ".avi", ".mov"}:
        raise ValueError("MP4 replay expects a video file (.mp4, .avi, .mov).")

    capture = cv2.VideoCapture(str(file_path))
    if not capture.isOpened():
        raise ValueError("Unable to open MP4 replay file.")

    frame_index = 0
    checksums: list[str] = []
    capture_times: list[str] = []
    base_time = datetime(2024, 1, 1, tzinfo=timezone.utc)

    while True:
        if max_frames and frame_index >= max_frames:
            break
        ok, frame = capture.read()
        if not ok:
            break
        frame_index += 1
        success, encoded = cv2.imencode(".jpg", frame)
        if not success:
            continue
        payload = encoded.tobytes()
        checksum = compute_bytes_checksum(payload)
        checksums.append(checksum)
        capture_times.append(
            (base_time + timedelta(seconds=(frame_index - 1) / float(replay_rate))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        )
        save_frame_bytes(source_id, frame_index, payload, extension=".jpg")

    capture.release()
    if frame_index == 0:
        raise ValueError("The MP4 replay file did not produce any valid frames.")

    manifest = {
        "source_id": source_id,
        "input_file": str(file_path),
        "frame_count": frame_index,
        "sequence_range": {"start": 1, "end": frame_index},
        "replay_rate": float(replay_rate),
        "checksums": checksums,
        "capture_timestamps": capture_times,
        "is_synthetic_timestamp": True,
    }
    manifest_path = write_manifest(Path("data/manifests") / f"{source_id}_manifest.json", manifest)
    manifest["manifest_path"] = str(manifest_path)
    manifest["schema_version"] = SCHEMA_VERSION
    return manifest


def run_replay(
    source_id: str,
    input_path: str | Path,
    replay_rate: float | int = DEFAULT_REPLAY_FPS,
    max_frames: int | None = None,
) -> dict:
    path = Path(input_path)
    if path.is_dir():
        image_files = _image_sequence_files(path)
        if image_files:
            return extract_frames_from_directory(source_id, path, replay_rate, max_frames=max_frames)
        mp4_files = sorted(path.glob("*.mp4"), key=lambda item: item.name.lower())
        if mp4_files:
            return extract_frames_from_mp4(source_id, mp4_files[0], replay_rate, max_frames=max_frames)
        raise ValueError("Replay directory does not contain an image sequence or MP4 file.")
    if path.suffix.lower() in {".mp4", ".avi", ".mov"}:
        return extract_frames_from_mp4(source_id, path, replay_rate, max_frames=max_frames)
    raise ValueError("Replay input must be an MP4 file or an image directory.")


class ReplaySession:
    def __init__(
        self,
        session_id: str,
        video_path: str | Path,
        camera_ids: list[str] | None = None,
        metadata: dict | None = None,
    ) -> None:
        self.session_id = session_id
        self.video_path = Path(video_path)
        self.camera_ids = camera_ids or []
        self.metadata = metadata or {}

    def exists(self) -> bool:
        return self.video_path.exists()

    def summary(self) -> str:
        return f"{self.session_id}: {self.video_path} ({len(self.camera_ids)} cameras)"

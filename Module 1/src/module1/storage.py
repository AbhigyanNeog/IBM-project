from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA_DIR, FRAMES_DIR, MANIFESTS_DIR, REJECTED_DIR


def ensure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def append_jsonl(path: Path, payload: dict) -> None:
    ensure_directory(path.parent)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, separators=(",", ":")) + "\n")


def write_json(path: Path, payload: object) -> None:
    ensure_directory(path.parent)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def save_frame_bytes(source_id: str, sequence: int, payload: bytes, extension: str = ".jpg") -> str:
    frame_dir = FRAMES_DIR / source_id
    ensure_directory(frame_dir)
    filename = f"{sequence:06d}{extension.lower()}"
    file_path = frame_dir / filename
    file_path.write_bytes(payload)
    return f"data/frames/{source_id}/{filename}"


def save_rejected_file(source_id: str, payload: bytes, extension: str = ".jpg", reason: str = "") -> str:
    ensure_directory(REJECTED_DIR)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    file_name = f"{timestamp}_{source_id}{extension.lower()}"
    path = REJECTED_DIR / file_name
    path.write_bytes(payload)
    if reason:
        reason_path = REJECTED_DIR / f"{file_name}.reason.txt"
        reason_path.write_text(reason, encoding="utf-8")
    return str(path.relative_to(Path(__file__).resolve().parents[2]))


def write_manifest(path: Path, manifest: dict) -> Path:
    ensure_directory(path.parent)
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


def save_dataset_manifest(dataset_key: str, manifest_id: str, manifest_data: dict) -> Path:
    target_dir = MANIFESTS_DIR / dataset_key
    ensure_directory(target_dir)
    file_path = target_dir / f"manifest_{manifest_id}.json"
    latest_path = target_dir / "manifest_latest.json"
    content = json.dumps(manifest_data, indent=2)
    file_path.write_text(content, encoding="utf-8")
    latest_path.write_text(content, encoding="utf-8")
    return file_path

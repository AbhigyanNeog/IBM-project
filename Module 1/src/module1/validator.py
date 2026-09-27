from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .config import ALLOWED_IMAGE_SUFFIXES, ALLOWED_REPLAY_SUFFIXES, MAX_FRAME_SIZE_BYTES, MIN_FRAME_HEIGHT, MIN_FRAME_WIDTH
from .schemas import SourceEntry


def validate_source(source: dict[str, Any]) -> bool:
    if not isinstance(source, dict):
        return False
    required = {"source_id", "name", "path"}
    if not required.issubset(source):
        return False
    if not isinstance(source["source_id"], str) or not source["source_id"].strip():
        return False
    if not isinstance(source["name"], str) or not source["name"].strip():
        return False
    if not isinstance(source["path"], str) or not source["path"].strip():
        return False
    return True


def validate_registry_payload(payload: dict[str, Any]) -> SourceEntry:
    if not isinstance(payload, dict):
        raise ValueError("Source registration payload must be a JSON object.")
    required = {"source_id", "type", "owner", "permitted_purpose", "expected_location", "enabled", "retention"}
    missing = sorted(required.difference(payload))
    if missing:
        raise ValueError(f"Missing required registry fields: {', '.join(missing)}")
    if payload["type"] not in {"camera", "replay", "image_sequence"}:
        raise ValueError("Unsupported source type.")
    return SourceEntry(**payload)


def validate_sequence_number(sequence: Any, last_seen: int | None) -> None:
    if sequence is None:
        raise ValueError("Sequence number is required.")
    try:
        sequence_int = int(sequence)
    except (TypeError, ValueError) as exc:
        raise ValueError("Sequence must be an integer.") from exc
    if last_seen is not None:
        if sequence_int == last_seen:
            raise ValueError("duplicate sequence")
        if sequence_int < last_seen:
            raise ValueError("out-of-order sequence")


def decode_base64_image(image_base64: str) -> bytes:
    if not isinstance(image_base64, str) or not image_base64.strip():
        raise ValueError("image_base64 is required.")
    if image_base64.startswith("data:image"):
        image_base64 = image_base64.split(",", 1)[1]
    try:
        return base64.b64decode(image_base64, validate=True)
    except Exception as exc:  # pragma: no cover - input validation branch
        raise ValueError("Invalid base64 image payload.") from exc


def validate_frame_bytes(payload: bytes, file_name: str | None = None) -> tuple[bytes, str]:
    if len(payload) == 0:
        raise ValueError("Frame payload is empty.")
    if len(payload) > MAX_FRAME_SIZE_BYTES:
        raise ValueError("Frame exceeds configured maximum size.")

    suffix = Path(file_name or "frame.jpg").suffix.lower()
    if suffix and suffix not in ALLOWED_IMAGE_SUFFIXES:
        raise ValueError("Unsupported frame image type.")
    if suffix in {".mp4"}:
        raise ValueError("Video payload is not accepted through frame ingestion.")

    array = np.frombuffer(payload, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Invalid frame image data.")
    height, width = image.shape[:2]
    if width < MIN_FRAME_WIDTH or height < MIN_FRAME_HEIGHT:
        raise ValueError("Frame dimensions are below configured minimums.")
    return payload, suffix or ".jpg"


def validate_replay_path(path: str | Path) -> Path:
    replay_path = Path(path)
    if not replay_path.exists():
        raise ValueError("Replay file does not exist.")
    suffix = replay_path.suffix.lower()
    if suffix in ALLOWED_REPLAY_SUFFIXES:
        return replay_path
    if replay_path.is_dir():
        return replay_path
    raise ValueError("Unsupported replay file type.")


def validate_timestamp(value: str | None) -> str:
    if not value:
        return ""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        from datetime import datetime

        datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Timestamp must be ISO-8601.") from exc
    return value


def is_valid_utc_iso(value: str | None) -> bool:
    if not value:
        return False
    if not value.endswith("Z"):
        return False
    try:
        from datetime import datetime

        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError:
        try:
            from datetime import datetime

            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return False
    return True


def validate_checksum(value: str) -> bool:
    return bool(re.fullmatch(r"sha256:[0-9a-f]{64}", value or ""))

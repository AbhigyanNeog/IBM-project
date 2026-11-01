from __future__ import annotations

import base64
import os
import re
import struct
import zlib
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .config import (
    ALLOWED_ANNOTATION_SUFFIXES,
    ALLOWED_GEOSPATIAL_SUFFIXES,
    ALLOWED_IMAGE_SUFFIXES,
    ALLOWED_REPLAY_SUFFIXES,
    ALLOWED_SOURCE_TYPES,
    MAX_FRAME_SIZE_BYTES,
    MIN_FRAME_HEIGHT,
    MIN_FRAME_WIDTH,
)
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
    required = {
        "source_id",
        "type",
        "owner",
        "permitted_purpose",
        "expected_location",
        "enabled",
        "retention",
    }
    missing = sorted(required.difference(payload))
    if missing:
        raise ValueError(f"Missing required registry fields: {', '.join(missing)}")
    if payload["type"] not in ALLOWED_SOURCE_TYPES:
        raise ValueError(f"Unsupported source type '{payload['type']}'.")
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
    if suffix in {".mp4", ".avi", ".mov"}:
        raise ValueError("Video payload is not accepted through frame ingestion.")

    array = np.frombuffer(payload, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Invalid frame image data.")
    height, width = image.shape[:2]
    if width < MIN_FRAME_WIDTH or height < MIN_FRAME_HEIGHT:
        raise ValueError("Frame dimensions are below configured minimums.")
    return payload, suffix or ".jpg"


def validate_image_file(file_path: str | Path) -> dict[str, Any]:
    path = Path(file_path)
    if not path.is_file():
        raise ValueError(f"Image file does not exist: {path}")
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_IMAGE_SUFFIXES:
        raise ValueError(f"Unsupported image extension '{suffix}': {path.name}")
    size = path.stat().st_size
    if size == 0:
        raise ValueError(f"Empty image file: {path.name}")
    if size > MAX_FRAME_SIZE_BYTES:
        raise ValueError(f"Image file size {size} exceeds maximum {MAX_FRAME_SIZE_BYTES}: {path.name}")
    data = path.read_bytes()
    array = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Corrupt or unreadable image file: {path.name}")
    height, width = img.shape[:2]
    if width < MIN_FRAME_WIDTH or height < MIN_FRAME_HEIGHT:
        raise ValueError(f"Image dimensions ({width}x{height}) below minimum ({MIN_FRAME_WIDTH}x{MIN_FRAME_HEIGHT})")
    return {"width": width, "height": height, "channels": img.shape[2] if len(img.shape) > 2 else 1, "size_bytes": size}


def validate_video_file(file_path: str | Path) -> dict[str, Any]:
    path = Path(file_path)
    if not path.is_file():
        raise ValueError(f"Video file does not exist: {path}")
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_REPLAY_SUFFIXES:
        raise ValueError(f"Unsupported video extension '{suffix}': {path.name}")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"OpenCV could not open video file: {path.name}")
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        raise ValueError(f"Failed to decode first frame from video: {path.name}")
    return {"frame_count": frame_count, "fps": fps, "width": width, "height": height, "size_bytes": path.stat().st_size}


def validate_mot17_annotation_record(line: str, line_no: int = 1) -> dict[str, Any]:
    line = line.strip()
    if not line:
        return {}
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 7:
        raise ValueError(f"Malformed MOT17 annotation line {line_no}: expected >= 7 comma-separated values, got {len(parts)}")
    try:
        frame_idx = int(parts[0])
        track_id = int(parts[1])
        bb_left = float(parts[2])
        bb_top = float(parts[3])
        bb_width = float(parts[4])
        bb_height = float(parts[5])
        conf = float(parts[6])
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Malformed numerical field in MOT17 annotation line {line_no}: {line}") from exc
    return {
        "frame_idx": frame_idx,
        "track_id": track_id,
        "bb_left": bb_left,
        "bb_top": bb_top,
        "bb_width": bb_width,
        "bb_height": bb_height,
        "conf": conf,
    }


def validate_visdrone_det_annotation_record(line: str, line_no: int = 1) -> dict[str, Any]:
    line = line.strip()
    if not line:
        return {}
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 8:
        raise ValueError(f"Malformed VisDrone-DET annotation line {line_no}: expected >= 8 comma-separated values, got {len(parts)}")
    try:
        bbox_left = int(parts[0])
        bbox_top = int(parts[1])
        bbox_width = int(parts[2])
        bbox_height = int(parts[3])
        score = int(parts[4])
        category = int(parts[5])
        truncation = int(parts[6])
        occlusion = int(parts[7])
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Malformed numerical field in VisDrone-DET annotation line {line_no}: {line}") from exc
    return {
        "bbox_left": bbox_left,
        "bbox_top": bbox_top,
        "bbox_width": bbox_width,
        "bbox_height": bbox_height,
        "score": score,
        "category": category,
        "truncation": truncation,
        "occlusion": occlusion,
    }


def validate_visdrone_mot_annotation_record(line: str, line_no: int = 1) -> dict[str, Any]:
    line = line.strip()
    if not line:
        return {}
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 10:
        raise ValueError(f"Malformed VisDrone-MOT annotation line {line_no}: expected >= 10 comma-separated values, got {len(parts)}")
    try:
        frame_idx = int(parts[0])
        target_id = int(parts[1])
        bbox_left = int(parts[2])
        bbox_top = int(parts[3])
        bbox_width = int(parts[4])
        bbox_height = int(parts[5])
        score = int(parts[6])
        category = int(parts[7])
        truncation = int(parts[8])
        occlusion = int(parts[9])
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Malformed numerical field in VisDrone-MOT annotation line {line_no}: {line}") from exc
    return {
        "frame_idx": frame_idx,
        "target_id": target_id,
        "bbox_left": bbox_left,
        "bbox_top": bbox_top,
        "bbox_width": bbox_width,
        "bbox_height": bbox_height,
        "score": score,
        "category": category,
        "truncation": truncation,
        "occlusion": occlusion,
    }


def validate_osm_pbf_file(file_path: str | Path) -> dict[str, Any]:
    path = Path(file_path)
    if not path.is_file():
        raise ValueError(f"OSM PBF file does not exist: {path}")
    size = path.stat().st_size
    if size < 32:
        raise ValueError(f"OSM PBF file is too small to be valid: {size} bytes")
    with path.open("rb") as f:
        header_len_bytes = f.read(4)
        if len(header_len_bytes) < 4:
            raise ValueError("Unexpected EOF reading OSM PBF header length.")
        header_len = struct.unpack(">I", header_len_bytes)[0]
        if header_len > 64 * 1024 or header_len <= 0:
            raise ValueError(f"Invalid OSM PBF header size: {header_len}")
        header_type_bytes = f.read(header_len)
        if b"OSMHeader" not in header_type_bytes:
            raise ValueError(f"OSM PBF missing OSMHeader block identifier in header.")
        block_len_bytes = f.read(4)
        if len(block_len_bytes) < 4:
            raise ValueError("Unexpected EOF reading first data block length.")
        block_len = struct.unpack(">I", block_len_bytes)[0]
        block_bytes = f.read(block_len)
        zlib_idx = block_bytes.find(b"x\x9c")
        metadata = {}
        if zlib_idx != -1:
            try:
                decomp = zlib.decompress(block_bytes[zlib_idx:])
                if b"OsmSchema" in decomp:
                    metadata["schema"] = "OsmSchema"
                if b"DenseNodes" in decomp:
                    metadata["dense_nodes"] = True
                match = re.search(rb"https?://[a-zA-Z0-9\./\-_]+", decomp)
                if match:
                    metadata["source_url"] = match.group(0).decode("utf-8", errors="ignore")
                match_tool = re.search(rb"osmium/[0-9\.]+", decomp)
                if match_tool:
                    metadata["generator"] = match_tool.group(0).decode("utf-8", errors="ignore")
            except Exception:
                pass
    return {"file_size_bytes": size, "format": "OSM_PBF", "header_len": header_len, "metadata": metadata}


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

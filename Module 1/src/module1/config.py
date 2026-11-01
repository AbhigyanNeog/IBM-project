from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
REPLAY_DIR = DATA_DIR / "replay"
FRAMES_DIR = DATA_DIR / "frames"
REJECTED_DIR = DATA_DIR / "rejected"
LOG_DIR = ROOT / "logs"
REGISTRY_PATH = DATA_DIR / "registry.json"
EVENTS_PATH = DATA_DIR / "events.jsonl"
HEALTH_PATH = DATA_DIR / "source_health.jsonl"
METRICS_PATH = DATA_DIR / "metrics.json"
MANIFESTS_DIR = DATA_DIR / "manifests"
DATASETS_DIR = DATA_DIR / "datasets"
EXTERNAL_DATASETS_DIR = ROOT.parent / "Datasets"

MAX_FRAME_SIZE_BYTES = int(os.getenv("MAX_FRAME_SIZE_MB", "10")) * 1024 * 1024
MIN_FRAME_WIDTH = int(os.getenv("MIN_FRAME_WIDTH", "64"))
MIN_FRAME_HEIGHT = int(os.getenv("MIN_FRAME_HEIGHT", "64"))
DEFAULT_REPLAY_FPS = float(os.getenv("DEFAULT_REPLAY_FPS", "2"))
SCHEMA_VERSION = "v1"
ALLOWED_SOURCE_TYPES = {
    "camera",
    "replay",
    "image_sequence",
    "video_dataset",
    "annotation_dataset",
    "geospatial_dataset",
}
ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}
ALLOWED_REPLAY_SUFFIXES = {".mp4", ".avi", ".mov"}
ALLOWED_ANNOTATION_SUFFIXES = {".txt", ".json", ".ini", ".csv"}
ALLOWED_GEOSPATIAL_SUFFIXES = {".osm.pbf", ".pbf", ".gpkg"}


@dataclass
class Settings:
    app_name: str = "module1"
    environment: str = "development"
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8000
    source_root: Path = REPLAY_DIR
    max_frame_size_bytes: int = MAX_FRAME_SIZE_BYTES
    min_frame_width: int = MIN_FRAME_WIDTH
    min_frame_height: int = MIN_FRAME_HEIGHT

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_name=os.getenv("APP_NAME", "module1"),
            environment=os.getenv("ENVIRONMENT", "development"),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
            host=os.getenv("MODULE1_HOST", "127.0.0.1"),
            port=int(os.getenv("MODULE1_PORT", "8000")),
            source_root=Path(os.getenv("SOURCE_ROOT", str(REPLAY_DIR))),
            max_frame_size_bytes=int(os.getenv("MAX_FRAME_SIZE_MB", "10")) * 1024 * 1024,
            min_frame_width=int(os.getenv("MIN_FRAME_WIDTH", "64")),
            min_frame_height=int(os.getenv("MIN_FRAME_HEIGHT", "64")),
        )


def load_settings() -> Settings:
    return Settings.from_env()

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


@dataclass
class SourceRecord:
    source_id: str
    name: str
    path: str
    format: str = "mp4"
    enabled: bool = True
    metadata: dict = field(default_factory=dict)


class SourceEntry(BaseModel):
    source_id: str
    type: str = "camera"
    owner: str = "module1"
    permitted_purpose: str = "controlled Module 1 testing"
    expected_location: str = "local-test-lab"
    enabled: bool = True
    retention: str = "test-only"
    dataset_name: str | None = None
    dataset_version: str | None = None
    dataset_split: str | None = None
    registration_timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    model_config = ConfigDict(extra="forbid")

    @field_validator(
        "source_id", "type", "owner", "permitted_purpose", "expected_location", "retention"
    )
    @classmethod
    def validate_non_empty(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Field must be a non-empty string.")
        return value

    def get(self, key: str, default: Any = None) -> Any:
        return self.model_dump().get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.model_dump()[key]


class SourceFrame(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    source_id: str
    captured_at: str
    received_at: str
    frame_ref: str
    sequence: int
    checksum: str
    authorization_status: str
    sequence_id: str | None = None
    original_filename: str | None = None
    is_synthetic_timestamp: bool = False
    schema_version: str = "v1"
    model_config = ConfigDict(extra="forbid")

    @field_validator("checksum")
    @classmethod
    def validate_checksum(cls, value: str) -> str:
        if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
            raise ValueError("checksum must match sha256:<64 lowercase hex chars>")
        return value


class SourceHealth(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    source_id: str
    state: str
    last_seen: str
    frame_rate: float
    time_offset_ms: float
    drop_count: int
    reason: str | None = None
    model_config = ConfigDict(extra="forbid")

    @property
    def status(self) -> str:
        return self.state

    @property
    def details(self) -> str:
        return self.reason or ""

    @property
    def is_healthy(self) -> bool:
        return self.state in {"active", "idle"}


class ReplayManifest(BaseModel):
    source_id: str
    input_file: str
    frame_count: int
    sequence_range: dict[str, int]
    replay_rate: float
    checksums: list[str]
    capture_timestamps: list[str]
    manifest_path: str | None = None
    schema_version: str = "v1"
    model_config = ConfigDict(extra="allow")


class DatasetManifest(BaseModel):
    manifest_id: str = Field(default_factory=lambda: str(uuid4()))
    ingestion_run_id: str = Field(default_factory=lambda: str(uuid4()))
    source_id: str
    dataset_name: str
    dataset_split: str | None = None
    original_dataset_path: str
    ingestion_start_time: str
    ingestion_end_time: str
    ingestion_status: str  # "completed", "partial", "failed"
    total_files_discovered: int = 0
    total_files_processed: int = 0
    total_files_accepted: int = 0
    total_files_rejected: int = 0
    total_images: int = 0
    total_annotations: int = 0
    total_sequences: int = 0
    checksum_summary: dict[str, Any] = Field(default_factory=dict)
    sequence_metadata: list[dict[str, Any]] = Field(default_factory=list)
    validation_results: dict[str, Any] = Field(default_factory=dict)
    errors_and_warnings: list[dict[str, Any]] = Field(default_factory=list)
    manifest_path: str | None = None
    schema_version: str = "v1"
    model_config = ConfigDict(extra="allow")


class MetricsSnapshot(BaseModel):
    accepted_frames: int = 0
    rejected_frames: int = 0
    effective_frame_rate: float = 0.0
    dropped_frames: int = 0
    frame_loss_percentage: float = 0.0
    ingestion_delay_ms: float = 0.0
    p50_ingestion_latency_ms: float = 0.0
    p95_ingestion_latency_ms: float = 0.0
    total_files_discovered: int = 0
    total_files_processed: int = 0
    total_files_accepted: int = 0
    total_files_rejected: int = 0
    checksum_failures: int = 0
    model_config = ConfigDict(extra="allow")

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

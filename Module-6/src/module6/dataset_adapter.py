"""Module 6 Offline Dataset Adapter Interface.

Defines the abstract contract for reading locally imported datasets in an air-gapped
environment, verifying their cryptographic integrity, iterating over raw records,
and converting them to internal Module 6 representations.
"""

from abc import ABC, abstractmethod
import json
from pathlib import Path
from typing import Any, Iterator, Optional, Union

from module6.dataset_checksum import calculate_sha256


class DatasetAdapter(ABC):
    """Abstract Base Class for offline dataset adapters."""

    def __init__(
        self,
        dataset_id: str,
        local_path: Union[str, Path],
        manifest_entry: Optional[dict[str, Any]] = None,
    ):
        """Initialize DatasetAdapter.

        Args:
            dataset_id: Identifier of the dataset.
            local_path: Absolute or relative path to the local dataset on disk.
            manifest_entry: Optional provenance metadata from datasets/manifest.json.
        """
        self._dataset_id = str(dataset_id).strip()
        self._local_path = Path(local_path).resolve()
        self._manifest_entry = dict(manifest_entry) if manifest_entry else {}

    @property
    def dataset_id(self) -> str:
        return self._dataset_id

    @property
    def local_path(self) -> Path:
        return self._local_path

    @property
    def metadata(self) -> dict[str, Any]:
        return dict(self._manifest_entry)

    def verify_integrity(self) -> tuple[bool, str]:
        """Verify that the local dataset file exists and matches manifest SHA-256 if recorded."""
        if not self._local_path.exists():
            return False, f"Dataset file does not exist on disk: '{self._local_path}'"

        expected_sha = self._manifest_entry.get("sha256", "").strip().lower()
        if expected_sha:
            actual_sha = calculate_sha256(self._local_path)
            if actual_sha != expected_sha:
                return (
                    False,
                    f"Integrity check failed for '{self._dataset_id}': expected {expected_sha}, computed {actual_sha}",
                )

        return True, f"Integrity check passed for '{self._dataset_id}'"

    @abstractmethod
    def iter_records(self) -> Iterator[dict[str, Any]]:
        """Yield raw records/items from the local dataset."""
        raise NotImplementedError

    @abstractmethod
    def to_internal_representation(self, record: dict[str, Any]) -> dict[str, Any]:
        """Convert a raw local dataset record into an internal standardized structure."""
        raise NotImplementedError

    def validate_record(self, record: dict[str, Any]) -> tuple[bool, list[str]]:
        """Validate an individual record structure (extensible by concrete adapters)."""
        if not isinstance(record, dict):
            return False, ["Record must be a dictionary object."]
        return True, []


class JsonlDatasetAdapter(DatasetAdapter):
    """Concrete adapter for reading offline newline-delimited JSON (.jsonl) datasets."""

    def iter_records(self) -> Iterator[dict[str, Any]]:
        """Yield parsed JSON records line-by-line from the local .jsonl file."""
        if not self._local_path.exists():
            raise FileNotFoundError(f"Dataset path not found: '{self._local_path}'")

        with open(self._local_path, "r", encoding="utf-8") as f:
            for line_no, line in enumerate(f, start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    record = json.loads(stripped)
                    yield record
                except json.JSONDecodeError as err:
                    raise ValueError(f"Invalid JSON at line {line_no} in '{self._local_path}': {err}") from err

    def to_internal_representation(self, record: dict[str, Any]) -> dict[str, Any]:
        """Map raw observation record to internal standardized observation dictionary."""
        return {
            "source_dataset": self._dataset_id,
            "record_id": record.get("record_id") or record.get("event_id") or record.get("id"),
            "timestamp": record.get("timestamp") or record.get("checked_at") or record.get("time"),
            "label": record.get("object_label") or record.get("class") or record.get("label"),
            "confidence": record.get("confidence", 1.0),
            "raw_payload": record,
        }


def create_dataset_adapter(
    dataset_id: str,
    local_path: Union[str, Path],
    manifest_entry: Optional[dict[str, Any]] = None,
) -> DatasetAdapter:
    """Factory function to instantiate appropriate dataset adapter based on dataset_id or path."""
    path = Path(local_path)
    clean_id = str(dataset_id).lower().strip()
    if "mot17" in clean_id or "mot17" in path.name.lower():
        from module6.mot17_adapter import Mot17DatasetAdapter

        return Mot17DatasetAdapter(
            dataset_id=dataset_id,
            local_path=path,
            manifest_entry=manifest_entry,
        )
    if path.suffix.lower() == ".jsonl":
        return JsonlDatasetAdapter(dataset_id=dataset_id, local_path=path, manifest_entry=manifest_entry)
    # Default to JsonlDatasetAdapter for structured records
    return JsonlDatasetAdapter(dataset_id=dataset_id, local_path=path, manifest_entry=manifest_entry)

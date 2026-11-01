from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from ..schemas import DatasetManifest


class BaseDatasetAdapter(ABC):
    """
    Standard interface for Module 1 dataset ingestion adapters.
    Adapters handle discovery, validation, metadata extraction, checksum generation,
    manifest creation, and sequence management without implementing detection or tracking.
    """

    def __init__(self, dataset_path: str | Path, source_id: str | None = None) -> None:
        self.dataset_path = Path(dataset_path)
        self.source_id = source_id or self.default_source_id()

    @abstractmethod
    def default_source_id(self) -> str:
        """Returns the default unique source ID for this dataset adapter."""
        pass

    @abstractmethod
    def discover(self) -> dict[str, Any]:
        """Discovers dataset sequences, frames, annotations, and metadata files."""
        pass

    @abstractmethod
    def validate(self, sample_limit: int | None = None) -> dict[str, Any]:
        """
        Validates dataset files (existence, format, dimensions, readability, annotation schema).
        Returns summary of valid and invalid files.
        """
        pass

    @abstractmethod
    def ingest(
        self,
        max_frames: int | None = None,
        verify_checksums: bool = True,
        save_manifest: bool = True,
    ) -> DatasetManifest:
        """
        Executes trusted ingestion, calculates SHA-256 checksums, preserves sequences and metadata,
        and generates an immutable DatasetManifest.
        """
        pass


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


# VisDrone category code mapping (official benchmark standard)
VISDRONE_CATEGORY_MAP: dict[int, str] = {
    0: "ignored_regions",
    1: "pedestrian",
    2: "people",
    3: "bicycle",
    4: "car",
    5: "van",
    6: "truck",
    7: "tricycle",
    8: "awning-tricycle",
    9: "bus",
    10: "motor",
    11: "others",
}


class VisDroneDatasetAdapter(DatasetAdapter):
    """Offline adapter for VisDrone Benchmark datasets (DET detection and MOT tracking).

    Supports reading unpacked VisDrone directory structures containing text annotations
    and image sequences. Does NOT execute model training or inference.
    """

    def __init__(
        self,
        dataset_id: str,
        local_path: Union[str, Path],
        manifest_entry: Optional[dict[str, Any]] = None,
        task_type: Optional[str] = None,
    ):
        super().__init__(dataset_id=dataset_id, local_path=local_path, manifest_entry=manifest_entry)
        self.task_type = (task_type or self._manifest_entry.get("task_type") or "detection").lower()

    def iter_records(self) -> Iterator[dict[str, Any]]:
        """Yield parsed annotation records across all discovered annotation files."""
        if not self._local_path.exists():
            raise FileNotFoundError(f"VisDrone dataset path not found: '{self._local_path}'")

        if self._local_path.is_file():
            if self._local_path.suffix.lower() == ".zip":
                raise ValueError(
                    f"VisDrone path '{self._local_path}' is an unextracted ZIP archive. "
                    "Extract the archive to a directory before iterating records."
                )
            annot_files = [self._local_path]
        else:
            # Check annotations/ subfolder or root
            annot_dir = self._local_path / "annotations"
            search_dir = annot_dir if annot_dir.is_dir() else self._local_path
            annot_files = sorted(search_dir.glob("*.txt"))

        for annot_file in annot_files:
            rel_source = annot_file.name
            with open(annot_file, "r", encoding="utf-8") as f:
                for line_no, line in enumerate(f, start=1):
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    tokens = [t.strip() for t in s.split(",") if t.strip()]
                    if len(tokens) < 7:
                        continue

                    # DET vs MOT token layout
                    is_tracking = self.task_type in ("tracking", "mot") or "mot" in self._dataset_id.lower()
                    if len(tokens) >= 8 and is_tracking:
                        # MOT layout: <frame_index>,<target_id>,<bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>
                        frame_idx = int(tokens[0])
                        track_id = int(tokens[1]) if int(tokens[1]) > 0 else None
                        bb_left = float(tokens[2])
                        bb_top = float(tokens[3])
                        bb_w = float(tokens[4])
                        bb_h = float(tokens[5])
                        score = float(tokens[6])
                        cat_id = int(tokens[7]) if len(tokens) > 7 else 0
                    else:
                        # DET layout: <bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>
                        frame_idx = 1
                        track_id = None
                        bb_left = float(tokens[0])
                        bb_top = float(tokens[1])
                        bb_w = float(tokens[2])
                        bb_h = float(tokens[3])
                        score = float(tokens[4])
                        cat_id = int(tokens[5]) if len(tokens) > 5 else 0

                    yield {
                        "dataset_id": self._dataset_id,
                        "file": rel_source,
                        "line": line_no,
                        "frame_number": frame_idx,
                        "track_id": track_id,
                        "bb_left": bb_left,
                        "bb_top": bb_top,
                        "bb_width": bb_w,
                        "bb_height": bb_h,
                        "confidence": score,
                        "category_id": cat_id,
                        "category_name": VISDRONE_CATEGORY_MAP.get(cat_id, "unknown"),
                    }

    def to_internal_representation(self, record: dict[str, Any]) -> dict[str, Any]:
        """Convert raw VisDrone annotation to internal standardized observation dictionary."""
        return {
            "source_dataset": self._dataset_id,
            "record_id": f"{record.get('file', 'img')}_f{record.get('frame_number', 1):05d}_c{record.get('category_id', 0)}",
            "frame_number": record.get("frame_number", 1),
            "track_id": record.get("track_id"),
            "label": record.get("category_name", "unknown"),
            "confidence": record.get("confidence", 1.0),
            "bbox": {
                "left": record.get("bb_left"),
                "top": record.get("bb_top"),
                "width": record.get("bb_width"),
                "height": record.get("bb_height"),
            },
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

    # 1. OpenStreetMap guard: OSM is verified cryptographically; processing owned by M3/M5
    if ".osm.pbf" in path.name.lower() or path.suffix.lower() == ".pbf" or "osm" in clean_id:
        raise ValueError(
            f"OpenStreetMap asset '{path.name}' is a regional vector topology file verified via SHA-256 "
            "checksums in Module 6; runtime GIS processing is owned downstream by Module 3 (Domain Fusion) "
            "and Module 5 (Shared Operational Picture)."
        )

    # 2. MOT17 Benchmark Adapter
    if "mot17" in clean_id or "mot17" in path.name.lower():
        from module6.mot17_adapter import Mot17DatasetAdapter

        return Mot17DatasetAdapter(
            dataset_id=dataset_id,
            local_path=path,
            manifest_entry=manifest_entry,
        )

    # 3. VisDrone Benchmark Adapter
    if "visdrone" in clean_id or "visdrone" in path.name.lower():
        return VisDroneDatasetAdapter(
            dataset_id=dataset_id,
            local_path=path,
            manifest_entry=manifest_entry,
        )

    # 4. JSONL format adapter
    if path.suffix.lower() == ".jsonl":
        return JsonlDatasetAdapter(dataset_id=dataset_id, local_path=path, manifest_entry=manifest_entry)

    # Default to JsonlDatasetAdapter for structured records
    return JsonlDatasetAdapter(dataset_id=dataset_id, local_path=path, manifest_entry=manifest_entry)


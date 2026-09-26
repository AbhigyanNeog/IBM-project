"""Module 6 Dataset Manifest Validator and Integrity Verifier.

Validates the structural schema and field semantics of datasets/manifest.json and
provides cryptographic checksum verification against local disk assets for air-gapped
provenance assurance.

CRITICAL DISTINCTION:
- Manifest Validation: Confirms metadata format, presence of required fields, and schema types.
- Checksum Verification: Reads actual disk bytes and compares newly computed SHA-256
  against the manifest record. A structurally valid manifest does NOT guarantee data integrity
  until checksum verification succeeds.
"""

import json
from pathlib import Path
import re
from typing import Any, Optional, Sequence, Union

from module6.dataset_checksum import calculate_sha256

REQUIRED_DATASET_FIELDS: tuple[str, ...] = (
    "dataset_id",
    "dataset_name",
    "source",
    "source_url",
    "license",
    "local_path",
    "file_count",
    "total_size_bytes",
    "sha256",
    "imported_at",
    "notes",
)

SHA256_HEX_PATTERN = re.compile(r"^[a-fA-F0-9]{64}$")
DATASET_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_\-]+$")


def validate_manifest_structure(data: Any) -> tuple[bool, list[str]]:
    """Validate the schema and structural integrity of a dataset manifest dictionary.

    Args:
        data: Parsed JSON data structure.

    Returns:
        Tuple of (is_valid: bool, errors: list[str]).
    """
    errors: list[str] = []

    if not isinstance(data, dict):
        return False, ["Manifest root must be a JSON object dictionary."]

    if "datasets" not in data:
        errors.append("Manifest root missing required 'datasets' key.")
        return False, errors

    datasets = data.get("datasets")
    if not isinstance(datasets, list):
        errors.append("Manifest 'datasets' field must be an array of dataset records.")
        return False, errors

    seen_ids: set[str] = set()

    for idx, entry in enumerate(datasets, start=1):
        prefix = f"Dataset #{idx}"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}: Record must be a dictionary object.")
            continue

        # Check all required fields
        for field_name in REQUIRED_DATASET_FIELDS:
            if field_name not in entry:
                errors.append(f"{prefix}: Missing required field '{field_name}'.")

        dataset_id = str(entry.get("dataset_id", "")).strip()
        prefix = f"Dataset '{dataset_id or f'#{idx}'}'"

        if not dataset_id:
            errors.append(f"{prefix}: 'dataset_id' cannot be empty.")
        elif not DATASET_ID_PATTERN.match(dataset_id):
            errors.append(
                f"{prefix}: 'dataset_id' '{dataset_id}' contains invalid characters (allowed: alphanumeric, _, -)."
            )
        elif dataset_id in seen_ids:
            errors.append(f"{prefix}: Duplicate 'dataset_id' '{dataset_id}' found.")
        else:
            seen_ids.add(dataset_id)

        dataset_name = str(entry.get("dataset_name", "")).strip()
        if not dataset_name:
            errors.append(f"{prefix}: 'dataset_name' cannot be empty.")

        file_count = entry.get("file_count")
        if not isinstance(file_count, int) or file_count < 0:
            errors.append(f"{prefix}: 'file_count' must be an integer >= 0 (got {file_count}).")

        total_size = entry.get("total_size_bytes")
        if not isinstance(total_size, int) or total_size < 0:
            errors.append(f"{prefix}: 'total_size_bytes' must be an integer >= 0 (got {total_size}).")

        sha256_val = str(entry.get("sha256", "")).strip()
        # Non-empty sha256 must be a 64-char hex string
        if sha256_val and not SHA256_HEX_PATTERN.match(sha256_val):
            errors.append(
                f"{prefix}: 'sha256' '{sha256_val}' is invalid (must be 64 hexadecimal characters or empty if unimported)."
            )

    return len(errors) == 0, errors


class DatasetManifest:
    """Manages loading, validating, and verifying the datasets/manifest.json registry."""

    def __init__(
        self,
        manifest_path: Optional[Union[str, Path]] = None,
        data: Optional[dict[str, Any]] = None,
        base_dir: Optional[Union[str, Path]] = None,
    ):
        """Initialize DatasetManifest.

        Args:
            manifest_path: Optional path to load manifest.json from.
            data: Optional pre-loaded manifest dictionary.
            base_dir: Base directory for resolving relative dataset paths.
        """
        self.manifest_path = Path(manifest_path).resolve() if manifest_path else None
        self.base_dir = Path(base_dir).resolve() if base_dir else (
            self.manifest_path.parent.parent if self.manifest_path else Path.cwd()
        )
        self._data: dict[str, Any] = data or {}

        if self.manifest_path and not self._data:
            self.load(self.manifest_path)

    def load(self, path: Union[str, Path]) -> "DatasetManifest":
        """Load manifest JSON file from disk."""
        target = Path(path).resolve()
        if not target.exists():
            raise FileNotFoundError(f"Manifest file not found: '{target}'")
        with open(target, "r", encoding="utf-8") as f:
            self._data = json.load(f)
        self.manifest_path = target
        return self

    @property
    def data(self) -> dict[str, Any]:
        return dict(self._data)

    @property
    def datasets(self) -> list[dict[str, Any]]:
        return list(self._data.get("datasets", []))

    def validate(self) -> tuple[bool, list[str]]:
        """Validate the structural schema of the loaded manifest.

        Does NOT perform disk checksum verification.
        """
        return validate_manifest_structure(self._data)

    def get_dataset(self, dataset_id: str) -> Optional[dict[str, Any]]:
        """Retrieve dataset entry dictionary by dataset_id."""
        for d in self.datasets:
            if d.get("dataset_id") == dataset_id:
                return dict(d)
        return None

    def list_dataset_ids(self) -> list[str]:
        """Return list of all registered dataset IDs."""
        return [d.get("dataset_id") for d in self.datasets if "dataset_id" in d]

    def verify_dataset_checksum(
        self,
        dataset_id: str,
        base_dir: Optional[Union[str, Path]] = None,
    ) -> tuple[bool, str]:
        """Perform cryptographic checksum verification for a locally imported dataset.

        Calculates the real SHA-256 of the on-disk file/directory and compares against
        the manifest entry.

        Args:
            dataset_id: Target dataset identifier.
            base_dir: Base directory override for relative paths.

        Returns:
            Tuple of (match: bool, status_message: str).
        """
        entry = self.get_dataset(dataset_id)
        if not entry:
            return False, f"Dataset '{dataset_id}' not found in manifest."

        local_path_str = entry.get("local_path", "").strip()
        expected_sha = entry.get("sha256", "").strip().lower()

        if not local_path_str:
            return False, f"Dataset '{dataset_id}' has not been imported locally (local_path is empty)."

        if not expected_sha:
            return False, f"Dataset '{dataset_id}' has no recorded SHA-256 checksum in manifest."

        effective_base = Path(base_dir).resolve() if base_dir else self.base_dir
        disk_path = Path(local_path_str)
        if not disk_path.is_absolute():
            disk_path = (effective_base / disk_path).resolve()

        if not disk_path.exists():
            return False, f"Dataset file does not exist on disk: '{disk_path}'"

        # Calculate actual hash from disk bytes
        actual_sha = calculate_sha256(disk_path)

        if actual_sha == expected_sha:
            return True, f"Checksum verification PASSED for '{dataset_id}' ({actual_sha[:12]}...)"

        return (
            False,
            f"Checksum MISMATCH for '{dataset_id}': expected '{expected_sha}', computed '{actual_sha}'",
        )

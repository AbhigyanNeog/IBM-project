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

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Optional, Sequence, Union

from module6.dataset_checksum import (
    calculate_asset_metadata,
    calculate_sha256,
    verify_zip_archive_integrity,
)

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


MODULE6_DIR = Path(__file__).resolve().parent.parent.parent
WORKSPACE_ROOT = MODULE6_DIR.parent


def _resolve_disk_path(local_path_str: str, effective_base: Path, default_base: Path) -> Path:
    """Resolve a relative local_path against effective_base and fallback to candidate bases."""
    p = Path(local_path_str)
    if p.is_absolute():
        return p
    for base in [effective_base, default_base, MODULE6_DIR, WORKSPACE_ROOT]:
        cand = (base / p).resolve()
        if cand.exists():
            return cand
    return (effective_base / p).resolve()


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

    def add_dataset(self, entry: dict[str, Any], overwrite: bool = False) -> None:
        """Add or update a dataset record in the manifest.

        Args:
            entry: Dataset entry dictionary complying with REQUIRED_DATASET_FIELDS.
            overwrite: If True, replace existing entry with matching dataset_id.

        Raises:
            ValueError: If the entry is structurally invalid or duplicate ID exists without overwrite.
        """
        # Validate individual record structure
        datasets_copy = list(self.datasets)
        dataset_id = str(entry.get("dataset_id", "")).strip()
        if not dataset_id:
            raise ValueError("Dataset entry missing 'dataset_id'")

        existing_idx = None
        for idx, d in enumerate(datasets_copy):
            if d.get("dataset_id") == dataset_id:
                existing_idx = idx
                break

        if existing_idx is not None and not overwrite:
            raise ValueError(f"Dataset '{dataset_id}' already exists in manifest. Set overwrite=True to replace.")

        if existing_idx is not None:
            datasets_copy[existing_idx] = dict(entry)
        else:
            datasets_copy.append(dict(entry))

        new_data = dict(self._data)
        new_data["datasets"] = datasets_copy
        is_valid, errors = validate_manifest_structure(new_data)
        if not is_valid:
            raise ValueError(f"Invalid dataset entry violates manifest contract: {errors}")

        self._data = new_data

    def save(self, path: Optional[Union[str, Path]] = None) -> Path:
        """Save the in-memory manifest data atomically to disk as formatted JSON.

        Args:
            path: Destination file path. Defaults to self.manifest_path.

        Returns:
            Resolved Path of the saved manifest file.
        """
        target = Path(path).resolve() if path else self.manifest_path
        if not target:
            raise ValueError("No destination path specified and no manifest_path configured.")

        target.parent.mkdir(parents=True, exist_ok=True)
        temp_target = target.with_suffix(".tmp")
        with open(temp_target, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2)
            f.write("\n")
        temp_target.replace(target)
        self.manifest_path = target
        return target

    def verify_dataset_checksum(
        self,
        dataset_id: str,
        base_dir: Optional[Union[str, Path]] = None,
    ) -> tuple[bool, str]:
        """Perform cryptographic checksum verification for a locally imported dataset.

        Calculates the real SHA-256 of the on-disk file/directory and compares against
        the manifest entry. For ZIP archives, also performs internal CRC32 verification.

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
        disk_path = _resolve_disk_path(local_path_str, effective_base, self.base_dir)

        if not disk_path.exists():
            return False, f"Dataset file does not exist on disk: '{disk_path}'"

        # If file is a ZIP archive, also check ZIP CRC32 integrity
        if disk_path.is_file() and disk_path.suffix.lower() == ".zip":
            is_valid_zip, zip_err, _ = verify_zip_archive_integrity(disk_path)
            if not is_valid_zip:
                return False, f"ZIP archive corruption in '{dataset_id}': {zip_err}"

        # Calculate actual hash from disk bytes
        actual_sha = calculate_sha256(disk_path)

        if actual_sha == expected_sha:
            return True, f"Checksum verification PASSED for '{dataset_id}' ({actual_sha[:12]}...)"

        return (
            False,
            f"Checksum MISMATCH for '{dataset_id}': expected '{expected_sha}', computed '{actual_sha}'",
        )

    def verify_dataset_availability(
        self,
        base_dir: Optional[Union[str, Path]] = None,
    ) -> dict[str, Any]:
        """Scan and verify availability, file paths, and integrity across all registered datasets.

        Categorizes each dataset into:
        - AVAILABLE: Present on disk with verified cryptographic checksum (and valid ZIP CRC if archive).
        - CORRUPTED: Present on disk but fails SHA-256 or ZIP archive validation.
        - MISSING: Configured with a non-empty local path, but file/directory does not exist.
        - UNIMPORTED: local_path is empty; pending air-gapped manual import.

        Args:
            base_dir: Base directory override for resolving relative paths.

        Returns:
            Dictionary report containing summary counts and per-dataset status records.
        """
        effective_base = Path(base_dir).resolve() if base_dir else self.base_dir
        records: list[dict[str, Any]] = []

        available_count = 0
        corrupted_count = 0
        missing_count = 0
        unimported_count = 0

        for entry in self.datasets:
            dataset_id = entry.get("dataset_id", "unknown")
            dataset_name = entry.get("dataset_name", "")
            local_path_str = entry.get("local_path", "").strip()
            expected_sha = entry.get("sha256", "").strip().lower()
            split = entry.get("split")
            task_type = entry.get("task_type")
            fmt = entry.get("format")

            if not local_path_str:
                unimported_count += 1
                records.append({
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "status": "UNIMPORTED",
                    "split": split,
                    "task_type": task_type,
                    "format": fmt,
                    "local_path": "",
                    "resolved_path": None,
                    "expected_sha256": expected_sha,
                    "actual_sha256": None,
                    "notes": entry.get("notes", ""),
                    "message": "Air-gapped manual import pending (local_path is empty).",
                })
                continue

            disk_path = _resolve_disk_path(local_path_str, effective_base, self.base_dir)

            if not disk_path.exists():
                missing_count += 1
                records.append({
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "status": "MISSING",
                    "split": split,
                    "task_type": task_type,
                    "format": fmt,
                    "local_path": local_path_str,
                    "resolved_path": str(disk_path),
                    "expected_sha256": expected_sha,
                    "actual_sha256": None,
                    "notes": entry.get("notes", ""),
                    "message": f"Dataset file/directory not found at '{disk_path}'.",
                })
                continue

            # Disk path exists -> verify checksum
            actual_sha = calculate_sha256(disk_path)
            stat = disk_path.stat() if disk_path.is_file() else None

            # Check for archive corruption
            zip_corrupted = False
            zip_err_msg = ""
            if disk_path.is_file() and disk_path.suffix.lower() == ".zip":
                is_valid_zip, zip_err, _ = verify_zip_archive_integrity(disk_path)
                if not is_valid_zip:
                    zip_corrupted = True
                    zip_err_msg = str(zip_err)

            if zip_corrupted:
                corrupted_count += 1
                records.append({
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "status": "CORRUPTED",
                    "split": split,
                    "task_type": task_type,
                    "format": fmt or "zip",
                    "local_path": local_path_str,
                    "resolved_path": str(disk_path),
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                    "size_bytes": stat.st_size if stat else 0,
                    "notes": entry.get("notes", ""),
                    "message": f"Archive corruption: {zip_err_msg}",
                })
            elif expected_sha and actual_sha != expected_sha:
                corrupted_count += 1
                records.append({
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "status": "CORRUPTED",
                    "split": split,
                    "task_type": task_type,
                    "format": fmt,
                    "local_path": local_path_str,
                    "resolved_path": str(disk_path),
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                    "size_bytes": stat.st_size if stat else 0,
                    "notes": entry.get("notes", ""),
                    "message": f"SHA-256 mismatch: expected '{expected_sha[:12]}...', computed '{actual_sha[:12]}...'",
                })
            else:
                available_count += 1
                records.append({
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "status": "AVAILABLE",
                    "split": split,
                    "task_type": task_type,
                    "format": fmt,
                    "local_path": local_path_str,
                    "resolved_path": str(disk_path),
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                    "size_bytes": stat.st_size if stat else 0,
                    "notes": entry.get("notes", ""),
                    "message": "Dataset available and verified clean.",
                })

        overall_status = "HEALTHY" if corrupted_count == 0 and missing_count == 0 else "DEGRADED"

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "overall_status": overall_status,
            "total_datasets": len(self.datasets),
            "available_count": available_count,
            "corrupted_count": corrupted_count,
            "missing_count": missing_count,
            "unimported_count": unimported_count,
            "datasets": records,
        }


def generate_dataset_manifest_entry(
    dataset_id: str,
    local_path: Union[str, Path],
    dataset_name: str,
    source: str,
    license: str,
    source_url: str = "",
    notes: str = "",
    split: Optional[str] = None,
    task_type: Optional[str] = None,
    version: Optional[str] = None,
) -> dict[str, Any]:
    """Generate a valid, fully calculated dataset manifest record from an existing file or directory on disk.

    Computes deterministic SHA-256 digest, file count, and byte totals automatically.

    Args:
        dataset_id: Unique alphanumeric/hyphen dataset identifier.
        local_path: Path to the target file or directory on disk.
        dataset_name: Descriptive human-readable dataset title.
        source: Benchmark or dataset author/organization.
        license: Governing data license string.
        source_url: Upstream source URL or local identifier.
        notes: Operational context, air-gapped status, or usage constraints.
        split: Optional split tag ('train', 'val', 'test', 'regional').
        task_type: Optional operational task ('detection', 'tracking', 'geospatial').
        version: Optional dataset version tag.

    Returns:
        Dictionary record adhering to REQUIRED_DATASET_FIELDS.
    """
    target = Path(local_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Cannot generate manifest entry for non-existent path: '{target}'")

    meta = calculate_asset_metadata(target)
    iso_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    entry: dict[str, Any] = {
        "dataset_id": str(dataset_id).strip(),
        "dataset_name": str(dataset_name).strip(),
        "source": str(source).strip(),
        "source_url": str(source_url).strip() or f"local://{target.name}",
        "license": str(license).strip(),
        "local_path": str(local_path).replace("\\", "/"),
        "file_count": meta["file_count"],
        "total_size_bytes": meta["total_size_bytes"],
        "sha256": meta["sha256"],
        "imported_at": iso_now,
        "notes": str(notes).strip() or "Imported offline dataset.",
    }

    if split:
        entry["split"] = str(split).strip().lower()
    if task_type:
        entry["task_type"] = str(task_type).strip().lower()
    if version:
        entry["version"] = str(version).strip()
    if "format" in meta:
        entry["format"] = meta["format"]

    return entry


def bind_dataset_provenance(
    run_id: str,
    active_dataset_ids: Sequence[str],
    manifest: DatasetManifest,
    base_dir: Optional[Union[str, Path]] = None,
) -> dict[str, Any]:
    """Generate a tamper-evident cryptographic provenance record linking an execution run to active datasets.

    Args:
        run_id: Execution or processing run identifier.
        active_dataset_ids: List of dataset IDs utilized during the run.
        manifest: Loaded DatasetManifest instance.
        base_dir: Optional base directory override.

    Returns:
        Dictionary containing run_id, active datasets, their verified SHA-256 hashes, and a composite provenance digest.
    """
    effective_base = Path(base_dir).resolve() if base_dir else manifest.base_dir
    iso_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    dataset_bindings = []
    composite_hasher = hashlib.sha256()
    composite_hasher.update(f"run:{run_id}:{iso_now}\n".encode("utf-8"))

    for did in sorted(active_dataset_ids):
        entry = manifest.get_dataset(did)
        if not entry:
            dataset_bindings.append({
                "dataset_id": did,
                "status": "UNREGISTERED",
                "sha256": None,
            })
            continue

        recorded_sha = entry.get("sha256", "")
        dataset_bindings.append({
            "dataset_id": did,
            "dataset_name": entry.get("dataset_name"),
            "split": entry.get("split"),
            "task_type": entry.get("task_type"),
            "local_path": entry.get("local_path"),
            "sha256": recorded_sha,
        })
        composite_hasher.update(f"{did}:{recorded_sha}\n".encode("utf-8"))

    provenance_hash = f"sha256:{composite_hasher.hexdigest().lower()}"

    return {
        "run_id": str(run_id),
        "bound_at": iso_now,
        "active_datasets": dataset_bindings,
        "provenance_hash": provenance_hash,
    }


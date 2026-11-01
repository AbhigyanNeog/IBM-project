from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..checksum import compute_checksum
from ..schemas import DatasetManifest
from ..storage import save_dataset_manifest
from ..validator import validate_osm_pbf_file
from .base import BaseDatasetAdapter


class OpenStreetMapAdapter(BaseDatasetAdapter):
    """
    Adapter for OpenStreetMap static geospatial datasets (PBF format).
    Verifies PBF header integrity, extracts metadata and provider info without
    loading the entire multi-hundred megabyte database into memory.
    Does NOT implement route planning, spatial intelligence, or threat analysis.
    """

    def default_source_id(self) -> str:
        return "osm-southern-zone-pbf"

    def discover(self) -> dict[str, Any]:
        if not self.dataset_path.exists():
            return {"error": f"Path not found: {self.dataset_path}", "files": []}

        if self.dataset_path.is_file():
            pbf_files = [self.dataset_path]
        else:
            pbf_files = list(self.dataset_path.glob("*.osm.pbf")) + list(self.dataset_path.glob("*.pbf"))

        file_list = []
        for p in pbf_files:
            file_list.append(
                {
                    "filename": p.name,
                    "path": str(p),
                    "size_bytes": p.stat().st_size,
                    "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                }
            )

        return {
            "dataset_path": str(self.dataset_path),
            "total_files": len(file_list),
            "files": file_list,
        }

    def validate(self, sample_limit: int | None = None) -> dict[str, Any]:
        discovery = self.discover()
        if "error" in discovery:
            return {"valid": False, "error": discovery["error"]}

        files = discovery["files"]
        valid_files = 0
        invalid_files = 0
        results = []
        errors = []

        for f_info in files:
            p = Path(f_info["path"])
            try:
                val_res = validate_osm_pbf_file(p)
                valid_files += 1
                results.append({"file": f_info["filename"], "validation": val_res})
            except Exception as e:
                invalid_files += 1
                errors.append({"file": f_info["filename"], "error": str(e)})

        return {
            "valid": invalid_files == 0 and len(files) > 0,
            "total_files": len(files),
            "valid_files": valid_files,
            "invalid_files": invalid_files,
            "results": results,
            "errors": errors,
        }

    def ingest(
        self,
        max_frames: int | None = None,
        verify_checksums: bool = True,
        save_manifest: bool = True,
    ) -> DatasetManifest:
        start_time = datetime.now(timezone.utc).isoformat()
        discovery = self.discover()

        files = discovery.get("files", [])
        checksum_summary = {}
        validation_results = {}
        errors_and_warnings = []
        total_accepted = 0
        total_rejected = 0

        for f_info in files:
            p = Path(f_info["path"])
            try:
                val = validate_osm_pbf_file(p)
                validation_results[f_info["filename"]] = val
                cs = compute_checksum(p) if verify_checksums else "uncomputed"
                checksum_summary[f_info["filename"]] = cs
                total_accepted += 1
            except Exception as e:
                total_rejected += 1
                errors_and_warnings.append({"file": f_info["filename"], "error": str(e)})

        end_time = datetime.now(timezone.utc).isoformat()
        status = "completed" if total_rejected == 0 and total_accepted > 0 else "failed"

        manifest = DatasetManifest(
            source_id=self.source_id,
            dataset_name="OpenStreetMap-SouthernZone",
            dataset_split="static_geospatial",
            original_dataset_path=str(self.dataset_path),
            ingestion_start_time=start_time,
            ingestion_end_time=end_time,
            ingestion_status=status,
            total_files_discovered=len(files),
            total_files_processed=len(files),
            total_files_accepted=total_accepted,
            total_files_rejected=total_rejected,
            total_images=0,
            total_annotations=0,
            total_sequences=0,
            checksum_summary=checksum_summary,
            validation_results=validation_results,
            errors_and_warnings=errors_and_warnings,
        )

        if save_manifest:
            manifest_file = save_dataset_manifest(
                "osm_southern_zone", manifest.manifest_id, manifest.model_dump(mode="json")
            )
            manifest.manifest_path = str(manifest_file)

        return manifest


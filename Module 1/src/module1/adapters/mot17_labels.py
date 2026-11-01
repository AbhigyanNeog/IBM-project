from __future__ import annotations

import configparser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..checksum import compute_checksum
from ..schemas import DatasetManifest
from ..storage import save_dataset_manifest
from ..validator import validate_mot17_annotation_record
from .base import BaseDatasetAdapter


class MOT17LabelsAdapter(BaseDatasetAdapter):
    """
    Adapter for MOT17Labels (ground truth and detection sequences).
    Preserves annotations, inspects seqinfo.ini, and generates sequence-level manifests.
    Does NOT interpret annotations for detection or tracking.
    """

    def default_source_id(self) -> str:
        return "mot17-labels-dataset"

    def discover(self) -> dict[str, Any]:
        if not self.dataset_path.exists():
            return {"error": f"Path not found: {self.dataset_path}", "sequences": []}

        sequences = []
        # Find all directories containing seqinfo.ini or gt/gt.txt or det/det.txt
        for seqinfo_path in self.dataset_path.rglob("seqinfo.ini"):
            seq_dir = seqinfo_path.parent
            seq_name = seq_dir.name
            split = seq_dir.parent.name if seq_dir.parent else "unknown"

            gt_file = seq_dir / "gt" / "gt.txt"
            det_file = seq_dir / "det" / "det.txt"

            seq_info = {
                "sequence_name": seq_name,
                "split": split,
                "seq_dir": str(seq_dir),
                "seqinfo_path": str(seqinfo_path),
                "has_gt": gt_file.exists(),
                "gt_path": str(gt_file) if gt_file.exists() else None,
                "has_det": det_file.exists(),
                "det_path": str(det_file) if det_file.exists() else None,
            }

            # Parse seqinfo.ini
            try:
                config = configparser.ConfigParser()
                config.read(seqinfo_path, encoding="utf-8")
                if "Sequence" in config:
                    seq_info["frameRate"] = config["Sequence"].getint("frameRate", 30)
                    seq_info["seqLength"] = config["Sequence"].getint("seqLength", 0)
                    seq_info["imWidth"] = config["Sequence"].getint("imWidth", 0)
                    seq_info["imHeight"] = config["Sequence"].getint("imHeight", 0)
                    seq_info["imExt"] = config["Sequence"].get("imExt", ".jpg")
            except Exception as e:
                seq_info["seqinfo_error"] = str(e)

            sequences.append(seq_info)

        return {
            "dataset_path": str(self.dataset_path),
            "total_sequences": len(sequences),
            "sequences": sequences,
        }

    def validate(self, sample_limit: int | None = None) -> dict[str, Any]:
        discovery = self.discover()
        if "error" in discovery:
            return {"valid": False, "error": discovery["error"]}

        sequences = discovery["sequences"]
        valid_sequences = 0
        invalid_sequences = 0
        total_annotations_validated = 0
        errors = []

        for seq in sequences:
            seq_errors = []
            # Check seqinfo
            if "seqinfo_error" in seq:
                seq_errors.append(f"Seqinfo error: {seq['seqinfo_error']}")

            # Validate gt.txt if present
            if seq.get("has_gt"):
                gt_path = Path(seq["gt_path"])
                try:
                    lines = gt_path.read_text(encoding="utf-8").splitlines()
                    lines_to_check = lines[:sample_limit] if sample_limit else lines
                    for idx, line in enumerate(lines_to_check, start=1):
                        validate_mot17_annotation_record(line, idx)
                        total_annotations_validated += 1
                except Exception as e:
                    seq_errors.append(f"GT error in {gt_path.name}: {e}")

            # Validate det.txt if present
            if seq.get("has_det"):
                det_path = Path(seq["det_path"])
                try:
                    lines = det_path.read_text(encoding="utf-8").splitlines()
                    lines_to_check = lines[:sample_limit] if sample_limit else lines
                    for idx, line in enumerate(lines_to_check, start=1):
                        validate_mot17_annotation_record(line, idx)
                        total_annotations_validated += 1
                except Exception as e:
                    seq_errors.append(f"DET error in {det_path.name}: {e}")

            if seq_errors:
                invalid_sequences += 1
                errors.append({"sequence": seq["sequence_name"], "errors": seq_errors})
            else:
                valid_sequences += 1

        return {
            "valid": invalid_sequences == 0,
            "total_sequences": len(sequences),
            "valid_sequences": valid_sequences,
            "invalid_sequences": invalid_sequences,
            "total_annotations_validated": total_annotations_validated,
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

        checksum_summary = {}
        sequence_metadata = []
        total_files = 0
        total_accepted = 0
        total_rejected = 0
        errors_and_warnings = []
        total_annotations = 0

        for seq in discovery.get("sequences", []):
            seq_meta = dict(seq)
            # Checksum seqinfo
            seqinfo_file = Path(seq["seqinfo_path"])
            if seqinfo_file.exists():
                total_files += 1
                cs = compute_checksum(seqinfo_file)
                checksum_summary[f"{seq['sequence_name']}/seqinfo.ini"] = cs
                total_accepted += 1

            # Checksum and count GT
            if seq.get("has_gt"):
                gt_file = Path(seq["gt_path"])
                total_files += 1
                try:
                    cs = compute_checksum(gt_file)
                    checksum_summary[f"{seq['sequence_name']}/gt.txt"] = cs
                    line_count = len(gt_file.read_text(encoding="utf-8").splitlines())
                    total_annotations += line_count
                    seq_meta["gt_records"] = line_count
                    total_accepted += 1
                except Exception as e:
                    total_rejected += 1
                    errors_and_warnings.append({"file": str(gt_file), "error": str(e)})

            # Checksum and count DET
            if seq.get("has_det"):
                det_file = Path(seq["det_path"])
                total_files += 1
                try:
                    cs = compute_checksum(det_file)
                    checksum_summary[f"{seq['sequence_name']}/det.txt"] = cs
                    line_count = len(det_file.read_text(encoding="utf-8").splitlines())
                    total_annotations += line_count
                    seq_meta["det_records"] = line_count
                    total_accepted += 1
                except Exception as e:
                    total_rejected += 1
                    errors_and_warnings.append({"file": str(det_file), "error": str(e)})

            sequence_metadata.append(seq_meta)

        end_time = datetime.now(timezone.utc).isoformat()
        status = "completed" if total_rejected == 0 else "partial"

        manifest = DatasetManifest(
            source_id=self.source_id,
            dataset_name="MOT17Labels",
            dataset_split="all",
            original_dataset_path=str(self.dataset_path),
            ingestion_start_time=start_time,
            ingestion_end_time=end_time,
            ingestion_status=status,
            total_files_discovered=total_files,
            total_files_processed=total_files,
            total_files_accepted=total_accepted,
            total_files_rejected=total_rejected,
            total_images=0,
            total_annotations=total_annotations,
            total_sequences=len(discovery.get("sequences", [])),
            checksum_summary=checksum_summary,
            sequence_metadata=sequence_metadata,
            errors_and_warnings=errors_and_warnings,
        )

        if save_manifest:
            manifest_file = save_dataset_manifest(
                "mot17_labels", manifest.manifest_id, manifest.model_dump(mode="json")
            )
            manifest.manifest_path = str(manifest_file)

        return manifest


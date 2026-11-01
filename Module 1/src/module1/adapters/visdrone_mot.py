from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..checksum import compute_checksum
from ..schemas import DatasetManifest
from ..storage import save_dataset_manifest
from ..validator import validate_image_file, validate_visdrone_mot_annotation_record
from .base import BaseDatasetAdapter


class VisDroneMOTAdapter(BaseDatasetAdapter):
    """
    Adapter for VisDrone-MOT dataset (train and val sequence splits).
    Identifies sequence directories and corresponding track annotation files.
    Preserves frame order and sequence boundaries, validates frame decodability,
    calculates SHA-256 checksums, and outputs ingestion manifests.
    Does NOT implement multi-object tracking.
    """

    def default_source_id(self) -> str:
        return "visdrone-mot-dataset"

    def _locate_dirs(self) -> tuple[Path | None, Path | None]:
        seq_root = None
        ann_root = None
        for cand in [self.dataset_path] + list(self.dataset_path.glob("VisDrone2019-MOT*")):
            if (cand / "sequences").exists():
                seq_root = cand / "sequences"
            if (cand / "annotations").exists():
                ann_root = cand / "annotations"
            if seq_root and ann_root:
                break
        return seq_root, ann_root

    def discover(self) -> dict[str, Any]:
        if not self.dataset_path.exists():
            return {"error": f"Path not found: {self.dataset_path}", "sequences": []}

        seq_root, ann_root = self._locate_dirs()
        sequences = []

        if seq_root and seq_root.exists():
            for seq_dir in sorted(seq_root.iterdir()):
                if not seq_dir.is_dir():
                    continue
                seq_name = seq_dir.name
                frames = sorted(
                    [
                        str(p)
                        for p in seq_dir.iterdir()
                        if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
                    ]
                )
                ann_file = (ann_root / f"{seq_name}.txt") if ann_root else None
                has_ann = ann_file.exists() if ann_file else False

                sequences.append(
                    {
                        "sequence_name": seq_name,
                        "seq_dir": str(seq_dir),
                        "frame_count": len(frames),
                        "first_frame": frames[0] if frames else None,
                        "last_frame": frames[-1] if frames else None,
                        "has_annotation": has_ann,
                        "annotation_path": str(ann_file) if has_ann else None,
                    }
                )

        return {
            "dataset_path": str(self.dataset_path),
            "seq_root": str(seq_root) if seq_root else None,
            "ann_root": str(ann_root) if ann_root else None,
            "total_sequences": len(sequences),
            "total_frames": sum(s["frame_count"] for s in sequences),
            "sequences": sequences,
        }

    def validate(self, sample_limit: int | None = 5) -> dict[str, Any]:
        discovery = self.discover()
        if "error" in discovery:
            return {"valid": False, "error": discovery["error"]}

        sequences = discovery["sequences"]
        valid_sequences = 0
        invalid_sequences = 0
        errors = []
        total_frames_checked = 0

        for seq in sequences:
            seq_dir = Path(seq["seq_dir"])
            seq_errors = []
            frames = sorted(
                [
                    p
                    for p in seq_dir.iterdir()
                    if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
                ]
            )

            if not frames:
                seq_errors.append("Sequence folder contains no image frames")
            else:
                to_check = frames[:sample_limit] if sample_limit else frames
                for f_p in to_check:
                    try:
                        validate_image_file(f_p)
                        total_frames_checked += 1
                    except Exception as e:
                        seq_errors.append(f"Frame validation failed in {f_p.name}: {e}")

            if seq.get("has_annotation"):
                ann_p = Path(seq["annotation_path"])
                try:
                    lines = ann_p.read_text(encoding="utf-8").splitlines()
                    for idx, line in enumerate(lines[:10], start=1):
                        validate_visdrone_mot_annotation_record(line, idx)
                except Exception as e:
                    seq_errors.append(f"Annotation validation failed in {ann_p.name}: {e}")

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
            "total_frames_checked": total_frames_checked,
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
        total_frames = 0
        total_annotations = 0
        errors_and_warnings = []

        for seq in discovery.get("sequences", []):
            seq_dir = Path(seq["seq_dir"])
            frames = sorted(
                [
                    p
                    for p in seq_dir.iterdir()
                    if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
                ]
            )
            if max_frames:
                frames = frames[:max_frames]

            seq_meta = dict(seq)
            seq_meta["ingested_frame_count"] = len(frames)
            frame_records = []

            for idx, f_p in enumerate(frames, start=1):
                total_files += 1
                try:
                    validate_image_file(f_p)
                    cs = compute_checksum(f_p) if verify_checksums else "uncomputed"
                    checksum_summary[f"{seq['sequence_name']}/{f_p.name}"] = cs
                    frame_records.append(
                        {
                            "sequence": idx,
                            "filename": f_p.name,
                            "path": str(f_p),
                            "checksum": cs,
                        }
                    )
                    total_accepted += 1
                    total_frames += 1
                except Exception as e:
                    total_rejected += 1
                    errors_and_warnings.append({"file": str(f_p), "error": str(e)})

            if seq.get("has_annotation"):
                ann_p = Path(seq["annotation_path"])
                total_files += 1
                try:
                    cs_ann = compute_checksum(ann_p) if verify_checksums else "uncomputed"
                    checksum_summary[f"annotations/{ann_p.name}"] = cs_ann
                    lines = ann_p.read_text(encoding="utf-8").splitlines()
                    total_annotations += len(lines)
                    total_accepted += 1
                    seq_meta["annotation_lines"] = len(lines)
                except Exception as e:
                    total_rejected += 1
                    errors_and_warnings.append({"file": str(ann_p), "error": str(e)})

            seq_meta["sample_frames"] = frame_records[:5]
            sequence_metadata.append(seq_meta)

        end_time = datetime.now(timezone.utc).isoformat()
        status = "completed" if total_rejected == 0 else "partial"

        manifest = DatasetManifest(
            source_id=self.source_id,
            dataset_name="VisDrone-MOT",
            dataset_split="val" if "val" in str(self.dataset_path).lower() else "train",
            original_dataset_path=str(self.dataset_path),
            ingestion_start_time=start_time,
            ingestion_end_time=end_time,
            ingestion_status=status,
            total_files_discovered=total_files,
            total_files_processed=total_files,
            total_files_accepted=total_accepted,
            total_files_rejected=total_rejected,
            total_images=total_frames,
            total_annotations=total_annotations,
            total_sequences=len(discovery.get("sequences", [])),
            checksum_summary=checksum_summary,
            sequence_metadata=sequence_metadata,
            errors_and_warnings=errors_and_warnings,
        )

        if save_manifest:
            manifest_file = save_dataset_manifest(
                "visdrone_mot", manifest.manifest_id, manifest.model_dump(mode="json")
            )
            manifest.manifest_path = str(manifest_file)

        return manifest


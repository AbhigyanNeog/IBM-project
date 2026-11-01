from __future__ import annotations

import configparser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..checksum import compute_checksum
from ..schemas import DatasetManifest
from ..storage import save_dataset_manifest
from ..validator import validate_image_file, validate_mot17_annotation_record
from .base import BaseDatasetAdapter


class MOT17Adapter(BaseDatasetAdapter):
    """
    Adapter for MOT17 video/image sequence datasets.
    Reads images in sequence order from img1/, preserves sequence IDs,
    validates dimensions, calculates SHA-256 checksums, and records det.txt metadata.
    """

    def default_source_id(self) -> str:
        return "mot17-dataset"

    def discover(self) -> dict[str, Any]:
        if not self.dataset_path.exists():
            return {"error": f"Path not found: {self.dataset_path}", "sequences": []}

        sequences = []
        for seqinfo_path in sorted(self.dataset_path.rglob("seqinfo.ini")):
            seq_dir = seqinfo_path.parent
            seq_name = seq_dir.name
            split = seq_dir.parent.name if seq_dir.parent else "unknown"

            img_dir = seq_dir / "img1"
            images = []
            if img_dir.exists():
                images = sorted(
                    [
                        str(p)
                        for p in img_dir.iterdir()
                        if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
                    ]
                )

            det_file = seq_dir / "det" / "det.txt"
            seq_info = {
                "sequence_name": seq_name,
                "split": split,
                "seq_dir": str(seq_dir),
                "seqinfo_path": str(seqinfo_path),
                "image_count": len(images),
                "has_det": det_file.exists(),
                "det_path": str(det_file) if det_file.exists() else None,
            }

            try:
                config = configparser.ConfigParser()
                config.read(seqinfo_path, encoding="utf-8")
                if "Sequence" in config:
                    seq_info["frameRate"] = config["Sequence"].getint("frameRate", 30)
                    seq_info["seqLength"] = config["Sequence"].getint("seqLength", len(images))
                    seq_info["imWidth"] = config["Sequence"].getint("imWidth", 0)
                    seq_info["imHeight"] = config["Sequence"].getint("imHeight", 0)
            except Exception as e:
                seq_info["seqinfo_error"] = str(e)

            sequences.append(seq_info)

        return {
            "dataset_path": str(self.dataset_path),
            "total_sequences": len(sequences),
            "total_images": sum(s["image_count"] for s in sequences),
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
        total_images_checked = 0

        for seq in sequences:
            seq_dir = Path(seq["seq_dir"])
            img_dir = seq_dir / "img1"
            seq_errors = []

            if not img_dir.exists():
                seq_errors.append("Missing img1 directory")
            else:
                img_files = sorted(
                    [
                        p
                        for p in img_dir.iterdir()
                        if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
                    ]
                )
                to_check = img_files[:sample_limit] if sample_limit else img_files
                for img_p in to_check:
                    try:
                        validate_image_file(img_p)
                        total_images_checked += 1
                    except Exception as e:
                        seq_errors.append(f"Image error in {img_p.name}: {e}")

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
            "total_images_checked": total_images_checked,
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
        total_images = 0
        errors_and_warnings = []

        for seq in discovery.get("sequences", []):
            seq_dir = Path(seq["seq_dir"])
            img_dir = seq_dir / "img1"
            img_files = (
                sorted(
                    [
                        p
                        for p in img_dir.iterdir()
                        if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
                    ]
                )
                if img_dir.exists()
                else []
            )

            if max_frames:
                img_files = img_files[:max_frames]

            seq_meta = dict(seq)
            seq_meta["ingested_frame_count"] = len(img_files)
            frame_records = []

            for idx, img_p in enumerate(img_files, start=1):
                total_files += 1
                try:
                    validate_image_file(img_p)
                    cs = compute_checksum(img_p) if verify_checksums else "uncomputed"
                    checksum_summary[f"{seq['sequence_name']}/{img_p.name}"] = cs
                    frame_records.append(
                        {
                            "sequence": idx,
                            "filename": img_p.name,
                            "path": str(img_p),
                            "checksum": cs,
                        }
                    )
                    total_accepted += 1
                    total_images += 1
                except Exception as e:
                    total_rejected += 1
                    errors_and_warnings.append({"file": str(img_p), "error": str(e)})

            seq_meta["frames"] = frame_records[:10]  # Store sample in sequence metadata
            sequence_metadata.append(seq_meta)

        end_time = datetime.now(timezone.utc).isoformat()
        status = "completed" if total_rejected == 0 else "partial"

        manifest = DatasetManifest(
            source_id=self.source_id,
            dataset_name="MOT17",
            dataset_split="all",
            original_dataset_path=str(self.dataset_path),
            ingestion_start_time=start_time,
            ingestion_end_time=end_time,
            ingestion_status=status,
            total_files_discovered=total_files,
            total_files_processed=total_files,
            total_files_accepted=total_accepted,
            total_files_rejected=total_rejected,
            total_images=total_images,
            total_annotations=0,
            total_sequences=len(discovery.get("sequences", [])),
            checksum_summary=checksum_summary,
            sequence_metadata=sequence_metadata,
            errors_and_warnings=errors_and_warnings,
        )

        if save_manifest:
            manifest_file = save_dataset_manifest(
                "mot17", manifest.manifest_id, manifest.model_dump(mode="json")
            )
            manifest.manifest_path = str(manifest_file)

        return manifest


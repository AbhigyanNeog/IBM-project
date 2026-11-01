from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..checksum import compute_checksum
from ..schemas import DatasetManifest
from ..storage import save_dataset_manifest
from ..validator import validate_image_file, validate_visdrone_det_annotation_record
from .base import BaseDatasetAdapter


class VisDroneDETAdapter(BaseDatasetAdapter):
    """
    Adapter for VisDrone-DET dataset (train and val splits).
    Pairs images with annotations, validates both images and bounding box record formats,
    calculates SHA-256 checksums, and generates ingestion manifests.
    Does NOT implement object detection.
    """

    def default_source_id(self) -> str:
        return "visdrone-det-dataset"

    def _locate_dirs(self) -> tuple[Path | None, Path | None]:
        img_dir = None
        ann_dir = None
        # Check direct or nested VisDrone2019-DET-*
        for cand in [self.dataset_path] + list(self.dataset_path.glob("VisDrone2019-DET*")):
            if (cand / "images").exists():
                img_dir = cand / "images"
            if (cand / "annotations").exists():
                ann_dir = cand / "annotations"
            if img_dir and ann_dir:
                break
        return img_dir, ann_dir

    def discover(self) -> dict[str, Any]:
        if not self.dataset_path.exists():
            return {"error": f"Path not found: {self.dataset_path}", "images": [], "annotations": []}

        img_dir, ann_dir = self._locate_dirs()
        images = []
        annotations = []
        pairs = []

        if img_dir and img_dir.exists():
            for p in sorted(img_dir.iterdir()):
                if p.suffix.lower() in {".jpg", ".jpeg", ".png"}:
                    images.append(str(p))

        if ann_dir and ann_dir.exists():
            for p in sorted(ann_dir.iterdir()):
                if p.suffix.lower() == ".txt":
                    annotations.append(str(p))

        # Check pairing
        img_stems = {Path(p).stem: p for p in images}
        ann_stems = {Path(p).stem: p for p in annotations}
        all_stems = sorted(set(img_stems.keys()).union(ann_stems.keys()))

        missing_annotations = []
        missing_images = []

        for stem in all_stems:
            has_img = stem in img_stems
            has_ann = stem in ann_stems
            if has_img and has_ann:
                pairs.append({"stem": stem, "image": img_stems[stem], "annotation": ann_stems[stem]})
            elif has_img:
                missing_annotations.append(img_stems[stem])
            else:
                missing_images.append(ann_stems[stem])

        return {
            "dataset_path": str(self.dataset_path),
            "image_dir": str(img_dir) if img_dir else None,
            "annotation_dir": str(ann_dir) if ann_dir else None,
            "total_images": len(images),
            "total_annotations": len(annotations),
            "matched_pairs": len(pairs),
            "missing_annotations_count": len(missing_annotations),
            "missing_images_count": len(missing_images),
            "pairs": pairs,
        }

    def validate(self, sample_limit: int | None = 20) -> dict[str, Any]:
        discovery = self.discover()
        if "error" in discovery:
            return {"valid": False, "error": discovery["error"]}

        pairs = discovery["pairs"]
        to_check = pairs[:sample_limit] if sample_limit else pairs

        valid_count = 0
        invalid_count = 0
        errors = []

        for pair in to_check:
            pair_errors = []
            img_p = Path(pair["image"])
            ann_p = Path(pair["annotation"])

            try:
                validate_image_file(img_p)
            except Exception as e:
                pair_errors.append(f"Image error: {e}")

            try:
                lines = ann_p.read_text(encoding="utf-8").splitlines()
                for idx, line in enumerate(lines, start=1):
                    validate_visdrone_det_annotation_record(line, idx)
            except Exception as e:
                pair_errors.append(f"Annotation error: {e}")

            if pair_errors:
                invalid_count += 1
                errors.append({"stem": pair["stem"], "errors": pair_errors})
            else:
                valid_count += 1

        return {
            "valid": invalid_count == 0,
            "total_checked": len(to_check),
            "valid_count": valid_count,
            "invalid_count": invalid_count,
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

        pairs = discovery.get("pairs", [])
        if max_frames:
            pairs = pairs[:max_frames]

        checksum_summary = {}
        total_files = 0
        total_accepted = 0
        total_rejected = 0
        total_images = 0
        total_annotations = 0
        errors_and_warnings = []

        for pair in pairs:
            img_p = Path(pair["image"])
            ann_p = Path(pair["annotation"])

            # Ingest image
            total_files += 1
            try:
                validate_image_file(img_p)
                cs_img = compute_checksum(img_p) if verify_checksums else "uncomputed"
                checksum_summary[f"images/{img_p.name}"] = cs_img
                total_accepted += 1
                total_images += 1
            except Exception as e:
                total_rejected += 1
                errors_and_warnings.append({"file": str(img_p), "error": str(e)})

            # Ingest annotation
            total_files += 1
            try:
                lines = ann_p.read_text(encoding="utf-8").splitlines()
                for idx, line in enumerate(lines, start=1):
                    validate_visdrone_det_annotation_record(line, idx)
                cs_ann = compute_checksum(ann_p) if verify_checksums else "uncomputed"
                checksum_summary[f"annotations/{ann_p.name}"] = cs_ann
                total_accepted += 1
                total_annotations += len(lines)
            except Exception as e:
                total_rejected += 1
                errors_and_warnings.append({"file": str(ann_p), "error": str(e)})

        end_time = datetime.now(timezone.utc).isoformat()
        status = "completed" if total_rejected == 0 else "partial"

        manifest = DatasetManifest(
            source_id=self.source_id,
            dataset_name="VisDrone-DET",
            dataset_split="val" if "val" in str(self.dataset_path).lower() else "train",
            original_dataset_path=str(self.dataset_path),
            ingestion_start_time=start_time,
            ingestion_end_time=end_time,
            ingestion_status=status,
            total_files_discovered=total_files,
            total_files_processed=total_files,
            total_files_accepted=total_accepted,
            total_files_rejected=total_rejected,
            total_images=total_images,
            total_annotations=total_annotations,
            total_sequences=0,
            checksum_summary=checksum_summary,
            errors_and_warnings=errors_and_warnings,
        )

        if save_manifest:
            manifest_file = save_dataset_manifest(
                "visdrone_det", manifest.manifest_id, manifest.model_dump(mode="json")
            )
            manifest.manifest_path = str(manifest_file)

        return manifest


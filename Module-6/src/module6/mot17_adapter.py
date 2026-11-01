"""Module 6 MOT17 Offline Dataset Adapter.

Provides an offline, air-gapped adapter for the MOT17 (Multiple Object Tracking Benchmark)
format, implementing the DatasetAdapter interface.

Supports:
- Local dataset directory structure discovery (train/test splits, direct sequence directories,
  or a single sequence directory).
- Offline reading of seqinfo.ini metadata, ground truth (gt.txt), and detections (det.txt).
- Deterministic cryptographic checksum calculation and integrity verification.
- Conversion of MOT17 annotations into a standardized internal representation preserving
  dataset identifier, sequence identifier, frame number, track identifier, bounding box,
  confidence, and frame/timestamp context without inventing unsupported fields.
- Record validation and detection of malformed annotations or dataset hierarchies.
- Strict air-gap operation with ZERO external network access or automatic downloads.
"""

from configparser import ConfigParser
import os
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence, Union

from module6.dataset_adapter import DatasetAdapter
from module6.dataset_checksum import (
    calculate_dataset_checksums,
    calculate_sha256,
    verify_zip_archive_integrity,
)


class Mot17DatasetAdapter(DatasetAdapter):
    """Adapter for reading locally available MOT17 benchmark datasets offline."""

    is_offline_only: bool = True

    def __init__(
        self,
        local_path: Union[str, Path],
        dataset_id: str = "mot17",
        manifest_entry: Optional[dict[str, Any]] = None,
        annotation_type: str = "auto",
        split: Optional[str] = None,
        strict: bool = True,
    ):
        """Initialize Mot17DatasetAdapter.

        Args:
            local_path: Path to the local MOT17 root directory or single sequence folder.
            dataset_id: Identifier for the dataset (default: "mot17").
            manifest_entry: Optional manifest entry dictionary from datasets/manifest.json.
            annotation_type: Type of annotations to iterate: 'auto' (prefers gt if available,
                             else det), 'gt', or 'det'.
            split: Optional filter for split ('train', 'test', or None for all).
            strict: If True, malformed lines or structures raise ValueError immediately.
        """
        # Support flexible positional arguments if local_path is dataset_id and vice versa
        if (
            isinstance(dataset_id, (str, Path))
            and (Path(str(dataset_id)).exists() or os.sep in str(dataset_id) or "/" in str(dataset_id))
            and not (Path(str(local_path)).exists() or os.sep in str(local_path) or "/" in str(local_path))
        ):
            local_path, dataset_id = dataset_id, local_path

        resolved_path = Path(local_path).resolve()
        super().__init__(
            dataset_id=str(dataset_id).strip(),
            local_path=resolved_path,
            manifest_entry=manifest_entry,
        )

        self._annotation_type = annotation_type.lower().strip()
        self._split_filter = split.lower().strip() if split else None
        self._strict = bool(strict)

    @property
    def annotation_type(self) -> str:
        return self._annotation_type

    @property
    def split(self) -> Optional[str]:
        return self._split_filter

    @property
    def strict(self) -> bool:
        return self._strict

    def detect_structure(self) -> tuple[bool, list[str]]:
        """Inspect the local path and verify whether a valid MOT17 structure exists.

        Returns:
            Tuple of (is_valid: bool, issues: list[str]).
        """
        issues: list[str] = []

        if not self._local_path.exists():
            return False, [f"Target path does not exist on disk: '{self._local_path}'"]

        if self._local_path.is_file() and self._local_path.suffix.lower() == ".zip":
            return False, [
                f"Target path '{self._local_path}' is a ZIP archive, not an extracted sequence directory. "
                "Extract MOT17.zip and MOT17Labels.zip to a merged sequence folder before iterating, "
                "or use Mot17DatasetAdapter.verify_archive_pair() to verify archive integrity."
            ]

        if not self._local_path.is_dir():
            return False, [f"Target path is not a directory: '{self._local_path}'"]

        seqs = self._find_sequence_dirs()
        if not seqs:
            issues.append(
                f"No valid MOT17 sequences found in '{self._local_path}'. "
                "Expected sequence directory containing 'seqinfo.ini' or 'gt/gt.txt' or 'det/det.txt'."
            )
            return False, issues

        # Verify each sequence's basic structure
        for seq_dir in seqs:
            has_gt = (seq_dir / "gt" / "gt.txt").is_file()
            has_det = (seq_dir / "det" / "det.txt").is_file()
            has_seqinfo = (seq_dir / "seqinfo.ini").is_file()

            if not (has_gt or has_det):
                issues.append(
                    f"Sequence '{seq_dir.name}' missing both gt/gt.txt and det/det.txt in '{seq_dir}'"
                )

            if has_seqinfo:
                try:
                    self._parse_seqinfo(seq_dir / "seqinfo.ini")
                except Exception as err:
                    issues.append(f"Sequence '{seq_dir.name}' has unparseable seqinfo.ini: {err}")

        return len(issues) == 0, issues

    def discover_sequences(self) -> list[dict[str, Any]]:
        """Discover and return metadata for all valid MOT17 sequences under the local path.

        Returns:
            List of dictionaries with sequence metadata.
        """
        if not self._local_path.exists() or not self._local_path.is_dir():
            return []

        seq_dirs = self._find_sequence_dirs()
        results: list[dict[str, Any]] = []

        for seq_dir in seq_dirs:
            info = self._get_sequence_info(seq_dir)
            results.append(info)

        return results

    def list_sequence_names(self) -> list[str]:
        """Return list of discovered sequence names."""
        return [s["name"] for s in self.discover_sequences()]

    def calculate_checksums(self) -> dict[str, Any]:
        """Compute SHA-256 checksums across all files in the MOT17 dataset directory."""
        if not self._local_path.exists():
            raise FileNotFoundError(f"MOT17 dataset path does not exist: '{self._local_path}'")
        return calculate_dataset_checksums(self._local_path)

    def iter_records(self) -> Iterator[dict[str, Any]]:
        """Yield raw parsed annotation records across all discovered sequences.

        Raises:
            FileNotFoundError: If the local path does not exist.
            NotADirectoryError: If the local path is not a directory.
            ValueError: If no valid MOT17 sequences exist or a record is malformed in strict mode.
        """
        if not self._local_path.exists():
            raise FileNotFoundError(f"MOT17 dataset path does not exist: '{self._local_path}'")
        if not self._local_path.is_dir():
            raise NotADirectoryError(f"MOT17 path is not a directory: '{self._local_path}'")

        seq_dirs = self._find_sequence_dirs()
        if not seq_dirs:
            raise ValueError(
                f"Malformed MOT17 dataset: No valid sequences found in '{self._local_path}'. "
                "Expected sequence directory containing 'seqinfo.ini' or 'gt/gt.txt' or 'det/det.txt'."
            )

        for seq_dir in seq_dirs:
            seq_info = self._get_sequence_info(seq_dir)
            annot_file, annot_type = self._resolve_annotation_file(seq_dir)

            if not annot_file or not annot_file.is_file():
                continue

            rel_source_file = annot_file.relative_to(self._local_path).as_posix()
            frame_rate = seq_info.get("frame_rate", 30.0)
            im_dir = seq_info.get("im_dir", "img1")
            im_ext = seq_info.get("im_ext", ".jpg")

            with open(annot_file, "r", encoding="utf-8") as f:
                for line_no, raw_line in enumerate(f, start=1):
                    line = raw_line.strip()
                    if not line or line.startswith("#"):
                        continue

                    # Delimiter: comma or whitespace
                    delimiter = "," if "," in line else None
                    tokens = [t.strip() for t in line.split(delimiter) if t.strip()]

                    if len(tokens) < 7:
                        if self._strict:
                            raise ValueError(
                                f"Malformed MOT17 record at line {line_no} in '{annot_file}': "
                                f"expected at least 7 fields, got {len(tokens)} ('{line}')"
                            )
                        continue

                    try:
                        frame_number = int(tokens[0])
                        raw_id = int(tokens[1])
                        bb_left = float(tokens[2])
                        bb_top = float(tokens[3])
                        bb_width = float(tokens[4])
                        bb_height = float(tokens[5])
                        confidence = float(tokens[6])
                    except (ValueError, IndexError) as parse_err:
                        if self._strict:
                            raise ValueError(
                                f"Invalid numeric field at line {line_no} in '{annot_file}': {parse_err}"
                            ) from parse_err
                        continue

                    class_id: Optional[int] = None
                    visibility: Optional[float] = None
                    world_coords: Optional[list[float]] = None

                    if annot_type == "gt":
                        if len(tokens) >= 8:
                            try:
                                class_id = int(float(tokens[7]))
                            except ValueError:
                                class_id = None
                        if len(tokens) >= 9:
                            try:
                                visibility = float(tokens[8])
                            except ValueError:
                                visibility = None
                    else:  # det
                        if len(tokens) >= 10:
                            try:
                                world_coords = [float(tokens[7]), float(tokens[8]), float(tokens[9])]
                            except ValueError:
                                world_coords = None

                    track_id = raw_id if raw_id > 0 else None
                    frame_filename = f"{im_dir}/{frame_number:06d}{im_ext}"
                    time_offset = round((frame_number - 1) / frame_rate, 4) if frame_rate > 0 else None

                    raw_record: dict[str, Any] = {
                        "dataset_id": self._dataset_id,
                        "sequence_id": seq_info["name"],
                        "frame_number": frame_number,
                        "track_id": track_id,
                        "bb_left": bb_left,
                        "bb_top": bb_top,
                        "bb_width": bb_width,
                        "bb_height": bb_height,
                        "confidence": confidence,
                        "annotation_type": annot_type,
                        "source_file": rel_source_file,
                        "frame_file": frame_filename,
                        "frame_rate": frame_rate,
                        "time_offset_seconds": time_offset,
                    }

                    if class_id is not None:
                        raw_record["class_id"] = class_id
                    if visibility is not None:
                        raw_record["visibility"] = visibility
                    if world_coords is not None:
                        raw_record["world_coords"] = world_coords

                    yield raw_record

    def to_internal_representation(self, record: dict[str, Any]) -> dict[str, Any]:
        """Convert a raw MOT17 record into a standardized internal representation.

        Preserves source information:
        - dataset identifier
        - sequence identifier
        - frame number
        - tracked object identifier
        - bounding box coordinates
        - confidence/detection information
        - source frame and timestamp context
        """
        seq_id = record.get("sequence_id", "unknown_seq")
        frame = record.get("frame_number", 0)
        track_id = record.get("track_id")
        track_label = f"id{track_id}" if track_id is not None else "det"
        record_id = f"{seq_id}_f{frame:06d}_{track_label}"

        # Extract bbox
        if "bbox" in record and isinstance(record["bbox"], dict):
            bbox = dict(record["bbox"])
        else:
            bbox = {
                "left": record.get("bb_left"),
                "top": record.get("bb_top"),
                "width": record.get("bb_width"),
                "height": record.get("bb_height"),
            }

        source_context = {
            "annotation_type": record.get("annotation_type", "gt"),
            "source_file": record.get("source_file"),
            "frame_image": record.get("frame_file"),
            "frame_rate": record.get("frame_rate"),
            "time_offset_seconds": record.get("time_offset_seconds"),
        }

        internal: dict[str, Any] = {
            "dataset_id": self._dataset_id,
            "source_dataset": self._dataset_id,
            "sequence_id": seq_id,
            "frame_number": frame,
            "track_id": track_id,
            "record_id": record_id,
            "bbox": bbox,
            "confidence": record.get("confidence", 1.0),
            "source_context": source_context,
        }

        if "class_id" in record and record["class_id"] is not None:
            internal["class_id"] = record["class_id"]

        if "visibility" in record and record["visibility"] is not None:
            internal["visibility"] = record["visibility"]

        if "world_coords" in record and record["world_coords"] is not None:
            internal["world_coords"] = record["world_coords"]

        # Preserve complete raw payload without alteration
        internal["raw_payload"] = record
        return internal

    def validate_record(self, record: dict[str, Any]) -> tuple[bool, list[str]]:
        """Validate structural schema and field value constraints for a MOT17 record.

        Supports validating either a raw dictionary or a converted internal representation.

        Args:
            record: Dictionary record to validate.

        Returns:
            Tuple of (is_valid: bool, errors: list[str]).
        """
        errors: list[str] = []
        if not isinstance(record, dict):
            return False, ["Record must be a dictionary object."]

        # 1. Sequence ID
        seq_id = record.get("sequence_id")
        if not seq_id or not isinstance(seq_id, str):
            errors.append("Record missing valid 'sequence_id' string.")

        # 2. Frame number
        frame = record.get("frame_number")
        if frame is None or not isinstance(frame, int) or frame < 1:
            errors.append(f"Invalid 'frame_number': must be an integer >= 1 (got {frame}).")

        # 3. Track ID (can be int or None)
        track_id = record.get("track_id")
        if track_id is not None and not isinstance(track_id, int):
            errors.append(f"Invalid 'track_id': must be an integer or None (got {track_id}).")

        # 4. Bounding Box
        if "bbox" in record and isinstance(record["bbox"], dict):
            bbox = record["bbox"]
            for coord in ("left", "top", "width", "height"):
                val = bbox.get(coord)
                if val is None or not isinstance(val, (int, float)):
                    errors.append(f"Invalid bbox coordinate '{coord}': expected numeric value (got {val}).")
            if isinstance(bbox.get("width"), (int, float)) and bbox["width"] < 0:
                errors.append(f"Invalid bbox 'width': cannot be negative (got {bbox['width']}).")
            if isinstance(bbox.get("height"), (int, float)) and bbox["height"] < 0:
                errors.append(f"Invalid bbox 'height': cannot be negative (got {bbox['height']}).")
        elif all(k in record for k in ("bb_left", "bb_top", "bb_width", "bb_height")):
            for coord in ("bb_left", "bb_top", "bb_width", "bb_height"):
                val = record.get(coord)
                if val is None or not isinstance(val, (int, float)):
                    errors.append(f"Invalid coordinate '{coord}': expected numeric value (got {val}).")
            if isinstance(record.get("bb_width"), (int, float)) and record["bb_width"] < 0:
                errors.append(f"Invalid 'bb_width': cannot be negative (got {record['bb_width']}).")
            if isinstance(record.get("bb_height"), (int, float)) and record["bb_height"] < 0:
                errors.append(f"Invalid 'bb_height': cannot be negative (got {record['bb_height']}).")
        else:
            errors.append("Record missing required bounding box coordinates.")

        # 5. Confidence
        conf = record.get("confidence")
        if conf is not None and not isinstance(conf, (int, float)):
            errors.append(f"Invalid 'confidence': expected float or int (got {conf}).")

        # 6. Visibility (if provided, must be in [0.0, 1.0])
        vis = record.get("visibility")
        if vis is not None:
            if not isinstance(vis, (int, float)) or not (0.0 <= vis <= 1.0):
                errors.append(f"Invalid 'visibility': must be a float between 0.0 and 1.0 (got {vis}).")

        return len(errors) == 0, errors

    # --------------------------------------------------------------------------
    # Internal Directory Discovery & Sequence Helpers
    # --------------------------------------------------------------------------

    def _find_sequence_dirs(self) -> list[Path]:
        """Locate all MOT17 sequence folders under the configured local path."""
        if not self._local_path.exists() or not self._local_path.is_dir():
            return []

        # If local_path itself is a sequence directory
        if self._is_sequence_dir(self._local_path):
            return [self._local_path]

        discovered: list[Path] = []

        # Check train/ and test/ subdirectories if they exist
        splits = ["train", "test"]
        if self._split_filter:
            splits = [self._split_filter]

        for split_name in splits:
            split_dir = self._local_path / split_name
            if split_dir.is_dir():
                for child in sorted(split_dir.iterdir()):
                    if self._is_sequence_dir(child):
                        discovered.append(child)

        # Check immediate children if no train/test split matched
        if not discovered and not self._split_filter:
            for child in sorted(self._local_path.iterdir()):
                if self._is_sequence_dir(child):
                    discovered.append(child)

        # As a fallback, recursively look for seqinfo.ini or gt.txt within 3 directory levels
        if not discovered:
            for p in sorted(self._local_path.rglob("seqinfo.ini")):
                parent = p.parent
                if self._is_sequence_dir(parent) and parent not in discovered:
                    discovered.append(parent)

        return discovered

    @staticmethod
    def _is_sequence_dir(path: Path) -> bool:
        """Return True if path represents a MOT17 sequence folder."""
        if not path.is_dir():
            return False
        has_seqinfo = (path / "seqinfo.ini").is_file()
        has_gt = (path / "gt" / "gt.txt").is_file()
        has_det = (path / "det" / "det.txt").is_file()
        return (has_gt or has_det) or (has_seqinfo and (path / "img1").is_dir())

    def _resolve_annotation_file(self, seq_dir: Path) -> tuple[Optional[Path], str]:
        """Determine whether to use gt.txt or det.txt based on configuration."""
        gt_file = seq_dir / "gt" / "gt.txt"
        det_file = seq_dir / "det" / "det.txt"

        if self._annotation_type == "gt":
            return (gt_file, "gt") if gt_file.is_file() else (None, "gt")
        if self._annotation_type == "det":
            return (det_file, "det") if det_file.is_file() else (None, "det")

        # "auto": Prefer gt if available, else det
        if gt_file.is_file():
            return gt_file, "gt"
        if det_file.is_file():
            return det_file, "det"
        return None, "none"

    def _get_sequence_info(self, seq_dir: Path) -> dict[str, Any]:
        """Extract sequence parameters from seqinfo.ini or fallback to defaults."""
        ini_path = seq_dir / "seqinfo.ini"
        if ini_path.is_file():
            try:
                return self._parse_seqinfo(ini_path)
            except Exception:
                pass

        # Fallback if seqinfo.ini is absent or malformed
        return {
            "name": seq_dir.name,
            "im_dir": "img1",
            "frame_rate": 30.0,
            "seq_length": -1,
            "im_width": -1,
            "im_height": -1,
            "im_ext": ".jpg",
            "path": str(seq_dir),
        }

    @staticmethod
    def _parse_seqinfo(ini_path: Path) -> dict[str, Any]:
        """Parse seqinfo.ini file using ConfigParser."""
        parser = ConfigParser()
        parser.read(ini_path, encoding="utf-8")
        section = (
            "Sequence"
            if parser.has_section("Sequence")
            else (parser.sections()[0] if parser.sections() else None)
        )

        if not section:
            raise ValueError(f"No valid section found in seqinfo.ini: '{ini_path}'")

        seq_name = parser.get(section, "name", fallback=ini_path.parent.name)
        im_dir = parser.get(section, "imDir", fallback="img1")
        frame_rate = parser.getfloat(section, "frameRate", fallback=30.0)
        seq_length = parser.getint(section, "seqLength", fallback=-1)
        im_width = parser.getint(section, "imWidth", fallback=-1)
        im_height = parser.getint(section, "imHeight", fallback=-1)
        im_ext = parser.get(section, "imExt", fallback=".jpg")

        return {
            "name": seq_name,
            "im_dir": im_dir,
            "frame_rate": frame_rate,
            "seq_length": seq_length,
            "im_width": im_width,
            "im_height": im_height,
            "im_ext": im_ext,
            "path": str(ini_path.parent),
        }

    @classmethod
    def find_real_dataset(
        cls,
        base_dir: Optional[Union[str, Path]] = None,
        custom_search_paths: Optional[Sequence[Union[str, Path]]] = None,
    ) -> Optional[Path]:
        """Detect if the real MOT17 benchmark exists locally on disk without downloading.

        Checks standard air-gapped locations:
        1. Environment variable MOT17_PATH
        2. datasets/raw/MOT17 or datasets/raw/mot17
        3. datasets/processed/MOT17 or datasets/processed/mot17
        4. Any custom_search_paths supplied.

        Returns:
            Path to existing MOT17 dataset directory if found, None otherwise.
        """
        candidates: list[Path] = []

        env_path = os.environ.get("MOT17_PATH")
        if env_path:
            candidates.append(Path(env_path))

        root = Path(base_dir).resolve() if base_dir else Path.cwd()
        candidates.extend([
            root / "datasets" / "raw" / "MOT17",
            root / "datasets" / "raw" / "mot17",
            root / "datasets" / "processed" / "MOT17",
            root / "datasets" / "processed" / "mot17",
        ])

        if custom_search_paths:
            candidates.extend(Path(p) for p in custom_search_paths)

        for candidate in candidates:
            if candidate.is_dir():
                adapter = cls(local_path=candidate)
                is_valid, _ = adapter.detect_structure()
                if is_valid:
                    return candidate

        return None

    @classmethod
    def verify_archive_pair(
        cls,
        images_zip: Union[str, Path],
        labels_zip: Union[str, Path],
    ) -> tuple[bool, list[str], dict[str, Any]]:
        """Verify the cryptographic integrity, internal CRC32s, and file structure of MOT17 archives.

        Validates both:
        - MOT17.zip (images archive)
        - MOT17Labels.zip (annotations archive)

        Args:
            images_zip: Path to MOT17.zip file.
            labels_zip: Path to MOT17Labels.zip file.

        Returns:
            Tuple of (is_valid: bool, issues: list[str], details: dict[str, Any]).
        """
        issues: list[str] = []
        details: dict[str, Any] = {}

        p_img = Path(images_zip).resolve()
        p_lbl = Path(labels_zip).resolve()

        # 1. Images archive verification
        ok_img, err_img, meta_img = verify_zip_archive_integrity(p_img)
        details["images_archive"] = meta_img
        if not ok_img:
            issues.append(f"MOT17 images archive verification failed: {err_img}")

        # 2. Labels archive verification
        ok_lbl, err_lbl, meta_lbl = verify_zip_archive_integrity(p_lbl)
        details["labels_archive"] = meta_lbl
        if not ok_lbl:
            issues.append(f"MOT17 labels archive verification failed: {err_lbl}")

        is_valid = len(issues) == 0
        details["pair_verified"] = is_valid
        return is_valid, issues, details



# Backward-compatible alias
MOT17DatasetAdapter = Mot17DatasetAdapter

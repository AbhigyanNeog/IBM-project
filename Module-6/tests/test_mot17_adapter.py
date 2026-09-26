"""Unit and integration tests for Module 6 MOT17 Offline Dataset Adapter.

Covers:
- Valid local MOT17-style sequence discovery, metadata parsing, and record iteration.
- Conversion of MOT17 annotations to standardized internal representations.
- Structural and field-level record validation (bboxes, frames, confidences).
- Rejection of malformed records (negative dimensions, invalid frame numbers, missing fields).
- Handling of missing dataset paths and empty/malformed directory structures.
- Strict air-gapped isolation (verification of zero network activity).
- Checksum and manifest integrity integration.
- Factory instantiation via create_dataset_adapter.
- Offline detection of real benchmark dataset availability.
"""

from pathlib import Path
import socket
import pytest

from module6 import (
    DatasetAdapter,
    MOT17DatasetAdapter,
    Mot17DatasetAdapter,
    calculate_sha256,
    create_dataset_adapter,
)

SYNTHETIC_FIXTURE_DIR = (
    Path(__file__).resolve().parent.parent / "fixtures" / "datasets" / "mot17_synthetic"
)
SYNTHETIC_SEQ_DIR = (
    SYNTHETIC_FIXTURE_DIR / "train" / "MOT17-02-FRCNN-SYNTHETIC"
)


# ==============================================================================
# 1. LOCAL MOT17-STYLE SEQUENCE DISCOVERY & PARSING
# ==============================================================================

def test_mot17_adapter_discovers_synthetic_sequence():
    """1. Adapter discovers sequences and parses seqinfo.ini metadata correctly."""
    assert SYNTHETIC_FIXTURE_DIR.exists(), f"Missing synthetic fixture: {SYNTHETIC_FIXTURE_DIR}"

    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    is_valid, issues = adapter.detect_structure()
    assert is_valid is True, f"Structure detection failed: {issues}"
    assert issues == []

    sequences = adapter.discover_sequences()
    assert len(sequences) == 1
    seq = sequences[0]
    assert seq["name"] == "MOT17-02-FRCNN-SYNTHETIC"
    assert seq["frame_rate"] == 30.0
    assert seq["seq_length"] == 3
    assert seq["im_width"] == 1920
    assert seq["im_height"] == 1080
    assert seq["im_dir"] == "img1"
    assert seq["im_ext"] == ".jpg"


def test_mot17_adapter_supports_single_sequence_path():
    """2. Adapter directly accepts a single sequence directory as local_path."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_SEQ_DIR)
    is_valid, issues = adapter.detect_structure()
    assert is_valid is True
    assert adapter.list_sequence_names() == ["MOT17-02-FRCNN-SYNTHETIC"]


def test_mot17_adapter_iterates_ground_truth_records():
    """3. Adapter iterates ground truth records (gt.txt) with expected fields."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR, annotation_type="gt")
    records = list(adapter.iter_records())
    assert len(records) == 6

    # Verify first record fields
    rec0 = records[0]
    assert rec0["sequence_id"] == "MOT17-02-FRCNN-SYNTHETIC"
    assert rec0["frame_number"] == 1
    assert rec0["track_id"] == 1
    assert rec0["bb_left"] == 100.0
    assert rec0["bb_top"] == 200.0
    assert rec0["bb_width"] == 50.0
    assert rec0["bb_height"] == 120.0
    assert rec0["confidence"] == 1.0
    assert rec0["class_id"] == 1
    assert rec0["visibility"] == 0.90
    assert rec0["annotation_type"] == "gt"
    assert rec0["frame_file"] == "img1/000001.jpg"
    assert rec0["frame_rate"] == 30.0
    assert rec0["time_offset_seconds"] == 0.0


def test_mot17_adapter_iterates_detection_records():
    """4. Adapter iterates detection records (det.txt) when requested."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR, annotation_type="det")
    records = list(adapter.iter_records())
    assert len(records) == 6

    rec0 = records[0]
    assert rec0["sequence_id"] == "MOT17-02-FRCNN-SYNTHETIC"
    assert rec0["frame_number"] == 1
    assert rec0["track_id"] is None  # -1 in source maps to None
    assert rec0["bb_left"] == 102.0
    assert rec0["bb_top"] == 198.0
    assert rec0["bb_width"] == 48.0
    assert rec0["bb_height"] == 122.0
    assert rec0["confidence"] == 0.91
    assert rec0["annotation_type"] == "det"


# ==============================================================================
# 2. STANDARDIZED RECORD CONVERSION
# ==============================================================================

def test_mot17_adapter_standardized_record_conversion():
    """5. Adapter converts raw MOT17 record to documented standardized representation."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    raw_records = list(adapter.iter_records())
    assert len(raw_records) > 0

    std = adapter.to_internal_representation(raw_records[0])

    # Check preserved core attributes
    assert std["dataset_id"] == "mot17"
    assert std["source_dataset"] == "mot17"
    assert std["sequence_id"] == "MOT17-02-FRCNN-SYNTHETIC"
    assert std["frame_number"] == 1
    assert std["track_id"] == 1
    assert std["record_id"] == "MOT17-02-FRCNN-SYNTHETIC_f000001_id1"

    # Check bounding box
    assert isinstance(std["bbox"], dict)
    assert std["bbox"]["left"] == 100.0
    assert std["bbox"]["top"] == 200.0
    assert std["bbox"]["width"] == 50.0
    assert std["bbox"]["height"] == 120.0

    # Check confidence
    assert std["confidence"] == 1.0

    # Check source frame/timestamp context
    ctx = std["source_context"]
    assert ctx["annotation_type"] == "gt"
    assert "gt.txt" in ctx["source_file"]
    assert ctx["frame_image"] == "img1/000001.jpg"
    assert ctx["frame_rate"] == 30.0
    assert ctx["time_offset_seconds"] == 0.0

    # Check optional fields preserved from source
    assert std["class_id"] == 1
    assert std["visibility"] == 0.90
    assert "raw_payload" in std


# ==============================================================================
# 3. RECORD VALIDATION
# ==============================================================================

def test_mot17_adapter_valid_record_passes_validation():
    """6. Valid raw and standardized records pass validate_record."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    for raw in adapter.iter_records():
        is_valid_raw, errs_raw = adapter.validate_record(raw)
        assert is_valid_raw is True, f"Raw record validation failed: {errs_raw}"

        std = adapter.to_internal_representation(raw)
        is_valid_std, errs_std = adapter.validate_record(std)
        assert is_valid_std is True, f"Standard record validation failed: {errs_std}"


def test_mot17_adapter_rejects_negative_bbox_dimensions():
    """7. Records with negative bounding box width or height are rejected."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    bad_record = {
        "sequence_id": "SEQ-01",
        "frame_number": 1,
        "track_id": 1,
        "bbox": {"left": 10.0, "top": 10.0, "width": -50.0, "height": 100.0},
    }
    is_valid, errs = adapter.validate_record(bad_record)
    assert is_valid is False
    assert any("width" in e and "negative" in e for e in errs)

    bad_record_raw = {
        "sequence_id": "SEQ-01",
        "frame_number": 1,
        "track_id": 1,
        "bb_left": 10.0,
        "bb_top": 10.0,
        "bb_width": 50.0,
        "bb_height": -100.0,
    }
    is_valid, errs = adapter.validate_record(bad_record_raw)
    assert is_valid is False
    assert any("bb_height" in e and "negative" in e for e in errs)


def test_mot17_adapter_rejects_invalid_frame_numbers():
    """8. Records with zero or negative frame number are rejected."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    bad_record = {
        "sequence_id": "SEQ-01",
        "frame_number": 0,
        "bbox": {"left": 10.0, "top": 10.0, "width": 50.0, "height": 100.0},
    }
    is_valid, errs = adapter.validate_record(bad_record)
    assert is_valid is False
    assert any("frame_number" in e for e in errs)


def test_mot17_adapter_rejects_missing_bbox_coordinates():
    """9. Records missing required bounding box coordinates are rejected."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    bad_record = {
        "sequence_id": "SEQ-01",
        "frame_number": 1,
        # missing bbox coordinates
    }
    is_valid, errs = adapter.validate_record(bad_record)
    assert is_valid is False
    assert any("bounding box" in e for e in errs)


def test_mot17_adapter_rejects_invalid_visibility_range():
    """10. Visibility values outside [0.0, 1.0] are rejected."""
    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    bad_record = {
        "sequence_id": "SEQ-01",
        "frame_number": 1,
        "bbox": {"left": 10.0, "top": 10.0, "width": 50.0, "height": 100.0},
        "visibility": 1.5,
    }
    is_valid, errs = adapter.validate_record(bad_record)
    assert is_valid is False
    assert any("visibility" in e for e in errs)


# ==============================================================================
# 4. PATH & STRUCTURE ERROR HANDLING
# ==============================================================================

def test_mot17_adapter_fails_on_missing_dataset_path(tmp_path: Path):
    """11. Adapter raises FileNotFoundError when local path does not exist."""
    non_existent = tmp_path / "does_not_exist_mot17"
    adapter = Mot17DatasetAdapter(local_path=non_existent)

    is_valid, issues = adapter.detect_structure()
    assert is_valid is False
    assert any("does not exist" in issue for issue in issues)

    with pytest.raises(FileNotFoundError):
        list(adapter.iter_records())

    ok, msg = adapter.verify_integrity()
    assert ok is False
    assert "does not exist" in msg


def test_mot17_adapter_rejects_malformed_empty_directory(tmp_path: Path):
    """12. Adapter detects and rejects directories containing no MOT17 sequences."""
    empty_dir = tmp_path / "empty_mot17"
    empty_dir.mkdir()

    adapter = Mot17DatasetAdapter(local_path=empty_dir)
    is_valid, issues = adapter.detect_structure()
    assert is_valid is False
    assert any("No valid MOT17 sequences found" in issue for issue in issues)

    with pytest.raises(ValueError, match="Malformed MOT17 dataset"):
        list(adapter.iter_records())


def test_mot17_adapter_strict_mode_rejects_corrupted_annotation_file(tmp_path: Path):
    """13. Strict mode raises ValueError on lines with fewer than 7 tokens or bad numbers."""
    seq_dir = tmp_path / "bad_seq"
    seq_dir.mkdir()
    (seq_dir / "gt").mkdir()
    # Write a corrupt gt file with unparseable fields
    (seq_dir / "gt" / "gt.txt").write_text("1,1,bad_float,200,50,120,1\n", encoding="utf-8")

    adapter = Mot17DatasetAdapter(local_path=seq_dir, strict=True)
    with pytest.raises(ValueError, match="Invalid numeric field"):
        list(adapter.iter_records())


# ==============================================================================
# 5. OFFLINE OPERATION & ISOLATION
# ==============================================================================

def test_mot17_adapter_strictly_offline(monkeypatch):
    """14. Adapter operations perform zero outbound network requests."""
    def forbid_network(*args, **kwargs):
        raise RuntimeError("Outbound network prohibited during offline MOT17 ingestion!")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)

    adapter = Mot17DatasetAdapter(local_path=SYNTHETIC_FIXTURE_DIR)
    is_valid, _ = adapter.detect_structure()
    assert is_valid is True

    records = list(adapter.iter_records())
    assert len(records) == 6

    for r in records:
        std = adapter.to_internal_representation(r)
        ok, _ = adapter.validate_record(std)
        assert ok is True

    checksum_res = adapter.calculate_checksums()
    assert checksum_res["file_count"] > 0


# ==============================================================================
# 6. CHECKSUM & INTEGRITY VERIFICATION
# ==============================================================================

def test_mot17_adapter_integrity_verification():
    """15. Adapter verifies integrity against manifest SHA-256."""
    # Compute actual composite hash of the synthetic fixture
    actual_sha = calculate_sha256(SYNTHETIC_FIXTURE_DIR)
    assert len(actual_sha) == 64

    # Matching hash
    adapter_valid = Mot17DatasetAdapter(
        local_path=SYNTHETIC_FIXTURE_DIR,
        manifest_entry={"sha256": actual_sha},
    )
    ok, msg = adapter_valid.verify_integrity()
    assert ok is True
    assert "passed" in msg.lower()

    # Mismatched hash
    adapter_tampered = Mot17DatasetAdapter(
        local_path=SYNTHETIC_FIXTURE_DIR,
        manifest_entry={"sha256": "0" * 64},
    )
    ok, msg = adapter_tampered.verify_integrity()
    assert ok is False
    assert "failed" in msg.lower()


# ==============================================================================
# 7. FACTORY & REAL DATASET DETECTION
# ==============================================================================

def test_create_dataset_adapter_factory_returns_mot17_adapter():
    """16. create_dataset_adapter instantiates Mot17DatasetAdapter for mot17 dataset_id."""
    adapter = create_dataset_adapter(
        dataset_id="mot17",
        local_path=SYNTHETIC_FIXTURE_DIR,
    )
    assert isinstance(adapter, Mot17DatasetAdapter)
    assert adapter.dataset_id == "mot17"


def test_mot17_find_real_dataset_reports_absent_cleanly(tmp_path: Path):
    """17. find_real_dataset reports None when real dataset is not present on disk."""
    # Pass clean empty directory as base_dir to guarantee no matches
    found = Mot17DatasetAdapter.find_real_dataset(base_dir=tmp_path)
    assert found is None

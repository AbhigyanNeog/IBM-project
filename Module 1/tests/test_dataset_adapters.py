import numpy as np
import pytest
from pathlib import Path
import cv2

from module1.adapters import (
    MOT17Adapter,
    MOT17LabelsAdapter,
    VisDroneDETAdapter,
    VisDroneMOTAdapter,
    OpenStreetMapAdapter,
)
from module1.validator import (
    validate_image_file,
    validate_mot17_annotation_record,
    validate_visdrone_det_annotation_record,
    validate_visdrone_mot_annotation_record,
    validate_osm_pbf_file,
)
from module1.checksum import compute_checksum, verify_file_checksum
from module1.source_registry import SourceRegistry
from module1.schemas import SourceEntry


@pytest.fixture
def temp_fixtures(tmp_path):
    fixtures_dir = tmp_path / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)

    # 1. Valid image
    valid_img_path = fixtures_dir / "valid_frame.jpg"
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    cv2.imwrite(str(valid_img_path), img)

    # 2. Corrupt image
    corrupt_img_path = fixtures_dir / "corrupt_frame.jpg"
    corrupt_img_path.write_bytes(b"NOT_AN_IMAGE_DATA_CORRUPT")

    # 3. Small image (under min dimensions)
    small_img_path = fixtures_dir / "small_frame.jpg"
    small_img = np.zeros((10, 10, 3), dtype=np.uint8)
    cv2.imwrite(str(small_img_path), small_img)

    return {
        "dir": fixtures_dir,
        "valid_img": valid_img_path,
        "corrupt_img": corrupt_img_path,
        "small_img": small_img_path,
    }


def test_valid_image_validation(temp_fixtures):
    meta = validate_image_file(temp_fixtures["valid_img"])
    assert meta["width"] == 100
    assert meta["height"] == 100


def test_corrupt_image_rejection(temp_fixtures):
    with pytest.raises(ValueError, match="Corrupt or unreadable"):
        validate_image_file(temp_fixtures["corrupt_img"])


def test_small_image_dimensions_rejection(temp_fixtures):
    with pytest.raises(ValueError, match="below minimum"):
        validate_image_file(temp_fixtures["small_img"])


def test_invalid_extension_rejection(temp_fixtures):
    bad_ext = temp_fixtures["dir"] / "test.txt"
    bad_ext.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported image extension"):
        validate_image_file(bad_ext)


def test_mot17_annotation_record_validation():
    # Valid record
    rec = validate_mot17_annotation_record("1,1,912,484,97,109,0,7,1", line_no=1)
    assert rec["frame_idx"] == 1
    assert rec["track_id"] == 1
    assert rec["bb_left"] == 912.0

    # Malformed record (missing fields)
    with pytest.raises(ValueError, match="expected >= 7"):
        validate_mot17_annotation_record("1,1,912", line_no=2)

    # Malformed non-numeric
    with pytest.raises(ValueError, match="Malformed numerical field"):
        validate_mot17_annotation_record("frame_one,1,912,484,97,109,0", line_no=3)


def test_visdrone_det_annotation_validation():
    valid_line = "871,572,54,92,1,4,0,0"
    rec = validate_visdrone_det_annotation_record(valid_line, line_no=1)
    assert rec["bbox_left"] == 871
    assert rec["category"] == 4

    with pytest.raises(ValueError, match="expected >= 8"):
        validate_visdrone_det_annotation_record("871,572", line_no=2)


def test_visdrone_mot_annotation_validation():
    valid_line = "102,0,38,666,71,88,1,1,1,0"
    rec = validate_visdrone_mot_annotation_record(valid_line, line_no=1)
    assert rec["frame_idx"] == 102
    assert rec["target_id"] == 0

    with pytest.raises(ValueError, match="expected >= 10"):
        validate_visdrone_mot_annotation_record("102,0,38", line_no=2)


def test_synthetic_mot17_adapter_ingest(tmp_path):
    seq_dir = tmp_path / "MOT17-synthetic" / "train" / "MOT17-01"
    img_dir = seq_dir / "img1"
    img_dir.mkdir(parents=True, exist_ok=True)

    # Create 3 frames
    for i in range(1, 4):
        f = img_dir / f"{i:06d}.jpg"
        cv2.imwrite(str(f), np.zeros((100, 100, 3), dtype=np.uint8))

    seqinfo = seq_dir / "seqinfo.ini"
    seqinfo.write_text("[Sequence]\nname=MOT17-01\nframeRate=30\nseqLength=3\n", encoding="utf-8")

    adapter = MOT17Adapter(tmp_path / "MOT17-synthetic")
    disc = adapter.discover()
    assert disc["total_sequences"] == 1
    assert disc["total_images"] == 3

    val = adapter.validate()
    assert val["valid"] is True

    manifest = adapter.ingest(save_manifest=False)
    assert manifest.ingestion_status == "completed"
    assert manifest.total_images == 3


def test_synthetic_visdrone_det_adapter_ingest(tmp_path):
    root = tmp_path / "VisDrone-synthetic"
    img_dir = root / "images"
    ann_dir = root / "annotations"
    img_dir.mkdir(parents=True, exist_ok=True)
    ann_dir.mkdir(parents=True, exist_ok=True)

    img = img_dir / "frame_001.jpg"
    cv2.imwrite(str(img), np.zeros((100, 100, 3), dtype=np.uint8))

    ann = ann_dir / "frame_001.txt"
    ann.write_text("10,20,30,40,1,1,0,0\n", encoding="utf-8")

    adapter = VisDroneDETAdapter(root)
    disc = adapter.discover()
    assert disc["matched_pairs"] == 1

    manifest = adapter.ingest(save_manifest=False)
    assert manifest.total_images == 1
    assert manifest.total_annotations == 1


def test_checksum_verification_file(temp_fixtures):
    cs = compute_checksum(temp_fixtures["valid_img"])
    assert cs.startswith("sha256:")
    assert verify_file_checksum(temp_fixtures["valid_img"], cs) is True
    assert verify_file_checksum(temp_fixtures["valid_img"], "sha256:0000000000000000000000000000000000000000000000000000000000000000") is False


def test_source_registry_unauthorized_rejection(tmp_path):
    reg_path = tmp_path / "reg.json"
    reg = SourceRegistry(reg_path)
    src = reg.register({
        "source_id": "test-cam-01",
        "type": "camera",
        "owner": "test",
        "permitted_purpose": "test",
        "expected_location": "lab",
        "enabled": False,
        "retention": "test-only"
    })
    assert src.enabled is False
    disabled = reg.get("test-cam-01")
    assert disabled.enabled is False


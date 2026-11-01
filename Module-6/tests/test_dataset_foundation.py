"""Tests for Module 6 Offline Dataset Ingestion Foundation.

Covers:
- Deterministic SHA-256 calculation for files and directory hierarchies.
- File size and metadata extraction.
- Manifest schema and field validation.
- Rejection of invalid manifest entries (missing fields, bad SHA-256 formats).
- Checksum verification detecting modifications and passing on pristine data.
- Air-gapped handling of specified but unimported datasets.
- Adapter abstraction and JSONL record iteration.
- Strict offline operation without network activity.
- Integrity of existing Module 6 contracts.
"""

from datetime import datetime
import json
from pathlib import Path
import socket
import pytest

from module6 import (
    DatasetAdapter,
    DatasetManifest,
    JsonlDatasetAdapter,
    TopicRegistry,
    VisDroneDatasetAdapter,
    bind_dataset_provenance,
    calculate_asset_metadata,
    calculate_dataset_checksums,
    calculate_file_metadata,
    calculate_sha256,
    create_dataset_adapter,
    generate_dataset_manifest_entry,
    validate_manifest_structure,
    verify_file_checksum,
    verify_zip_archive_integrity,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "datasets" / "sample"
MANIFEST_FILE = Path(__file__).resolve().parent.parent / "datasets" / "manifest.json"


# ==============================================================================
# 1. SHA-256 & METADATA TESTS (Requirements 12.1 - 12.3)
# ==============================================================================

def test_sha256_is_deterministic(tmp_path: Path):
    """1. SHA-256 is deterministic across multiple calculations."""
    test_file = tmp_path / "deterministic.txt"
    test_file.write_text("PS-1 Air-Gapped Hierarchical AI System\n", encoding="utf-8")

    hash1 = calculate_sha256(test_file)
    hash2 = calculate_sha256(test_file)
    hash3 = calculate_sha256(test_file)

    assert hash1 == hash2 == hash3
    assert len(hash1) == 64
    assert hash1.islower()


def test_file_size_calculated_correctly(tmp_path: Path):
    """2. File size is calculated accurately in bytes."""
    test_file = tmp_path / "size_test.bin"
    # Write exactly 1024 bytes
    content = b"X" * 1024
    test_file.write_bytes(content)

    meta = calculate_file_metadata(test_file)
    assert meta["size_bytes"] == 1024
    assert meta["filename"] == "size_test.bin"
    assert len(meta["sha256"]) == 64
    assert "modified_at" in meta


def test_dataset_checksum_generation_works(tmp_path: Path):
    """3. Dataset directory traversal and composite checksum generation works."""
    data_dir = tmp_path / "dataset_dir"
    data_dir.mkdir()
    (data_dir / "f1.txt").write_text("file 1 content\n", encoding="utf-8")
    sub_dir = data_dir / "subdir"
    sub_dir.mkdir()
    (sub_dir / "f2.txt").write_text("file 2 content\n", encoding="utf-8")

    checksum_res = calculate_dataset_checksums(data_dir)
    assert checksum_res["file_count"] == 2
    assert checksum_res["total_size_bytes"] > 0
    assert len(checksum_res["sha256"]) == 64
    assert "f1.txt" in checksum_res["files"]
    assert "subdir/f2.txt" in checksum_res["files"]

    # Verify directory hash is deterministic
    checksum_res_2 = calculate_dataset_checksums(data_dir)
    assert checksum_res["sha256"] == checksum_res_2["sha256"]


# ==============================================================================
# 2. MANIFEST VALIDATION TESTS (Requirements 12.4 - 12.6)
# ==============================================================================

def test_valid_manifest_passes_validation():
    """4. Valid datasets/manifest.json passes schema validation."""
    assert MANIFEST_FILE.exists(), f"Missing manifest file: {MANIFEST_FILE}"
    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    is_valid, errors = manifest.validate()

    assert is_valid is True, f"Manifest validation failed: {errors}"
    assert errors == []

    dataset_ids = manifest.list_dataset_ids()
    # Must document the 5 PS-1 sources + synthetic sample
    for expected_id in ["sample_synthetic", "mot17", "visdrone", "opensky", "celestrak", "osm_india"]:
        assert expected_id in dataset_ids, f"Expected dataset '{expected_id}' not found in manifest."


def test_missing_required_manifest_data_is_rejected():
    """5. Missing required manifest fields are strictly rejected."""
    corrupt_manifest = {
        "datasets": [
            {
                "dataset_id": "test_missing",
                "dataset_name": "Incomplete Record",
                # missing source, source_url, license, local_path, etc.
            }
        ]
    }
    is_valid, errors = validate_manifest_structure(corrupt_manifest)
    assert is_valid is False
    assert any("Missing required field" in err for err in errors)


def test_invalid_sha256_format_is_rejected():
    """6. Invalid SHA-256 format (non-hex, wrong length) is rejected."""
    corrupt_manifest = {
        "datasets": [
            {
                "dataset_id": "bad_hash_dataset",
                "dataset_name": "Bad Hash Dataset",
                "source": "Manual",
                "source_url": "https://example.com",
                "license": "MIT",
                "local_path": "path/to/file",
                "file_count": 1,
                "total_size_bytes": 100,
                "sha256": "invalid_not_64_hex_characters",
                "imported_at": "2026-09-23T12:00:00Z",
                "notes": "Test invalid hash",
            }
        ]
    }
    is_valid, errors = validate_manifest_structure(corrupt_manifest)
    assert is_valid is False
    assert any("sha256" in err and "invalid" in err for err in errors)


# ==============================================================================
# 3. CHECKSUM VERIFICATION & TAMPER DETECTION (Requirements 12.7 - 12.8)
# ==============================================================================

def test_modified_file_causes_checksum_mismatch(tmp_path: Path):
    """7. Tampered or modified file causes checksum verification to fail."""
    test_file = tmp_path / "tamper_test.jsonl"
    test_file.write_text('{"record": 1}\n', encoding="utf-8")
    original_sha = calculate_sha256(test_file)

    # Checksum matches original
    assert verify_file_checksum(test_file, original_sha) is True

    # Tamper with file
    test_file.write_text('{"record": 1, "tampered": true}\n', encoding="utf-8")

    # Verification must fail
    assert verify_file_checksum(test_file, original_sha) is False

    # Verify manifest-level tamper detection
    manifest_data = {
        "datasets": [
            {
                "dataset_id": "tamper_test",
                "dataset_name": "Tamper Test",
                "source": "Local",
                "source_url": "local://",
                "license": "MIT",
                "local_path": str(test_file),
                "file_count": 1,
                "total_size_bytes": 14,
                "sha256": original_sha,
                "imported_at": "2026-09-23T12:00:00Z",
                "notes": "Tamper test",
            }
        ]
    }
    manifest = DatasetManifest(data=manifest_data)
    matched, msg = manifest.verify_dataset_checksum("tamper_test")
    assert matched is False
    assert "MISMATCH" in msg


def test_unmodified_file_passes_checksum_verification():
    """8. Unmodified local file passes cryptographic checksum verification."""
    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    matched, msg = manifest.verify_dataset_checksum("sample_synthetic")
    assert matched is True
    assert "PASSED" in msg


def test_unimported_dataset_handling():
    """Air-gapped handling: unimported datasets report clean pending status."""
    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    # mot17 has not been imported locally yet
    matched, msg = manifest.verify_dataset_checksum("mot17")
    assert matched is False
    assert "not been imported locally" in msg


# ==============================================================================
# 4. ADAPTER ABSTRACTION & SYNTHETIC ITERATION (Requirements 12.9)
# ==============================================================================

def test_synthetic_fixture_can_be_iterated_by_adapter():
    """9. Synthetic fixture can be verified and iterated by DatasetAdapter."""
    sample_file = FIXTURES_DIR / "sample_observations.jsonl"
    assert sample_file.exists()

    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    entry = manifest.get_dataset("sample_synthetic")
    assert entry is not None

    adapter = create_dataset_adapter(
        dataset_id="sample_synthetic",
        local_path=sample_file,
        manifest_entry=entry,
    )

    # Check integrity verification via adapter
    is_intact, status = adapter.verify_integrity()
    assert is_intact is True
    assert "passed" in status.lower()

    # Iterate records
    records = list(adapter.iter_records())
    assert len(records) == 4

    # Verify first record fields
    rec1 = records[0]
    assert rec1["dataset_type"] == "synthetic_test_dataset"
    assert rec1["record_id"] == "obs-001"
    assert rec1["object_label"] == "tabletop_box"

    # Convert to internal representation
    internal = adapter.to_internal_representation(rec1)
    assert internal["source_dataset"] == "sample_synthetic"
    assert internal["record_id"] == "obs-001"
    assert internal["label"] == "tabletop_box"
    assert internal["confidence"] == 0.95
    assert "raw_payload" in internal


# ==============================================================================
# 5. OFFLINE OPERATION & CONTRACT INVARIANCE (Requirements 12.10 - 12.11)
# ==============================================================================

def test_dataset_foundation_operates_entirely_offline(monkeypatch):
    """10. Dataset foundation operations execute with zero external network access."""
    # Poison socket connection attempts to guarantee no outbound network calls
    def forbid_network(*args, **kwargs):
        raise RuntimeError("Network connection attempted during offline dataset operation!")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)

    # All dataset operations must succeed completely offline
    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    is_valid, _ = manifest.validate()
    assert is_valid is True

    matched, _ = manifest.verify_dataset_checksum("sample_synthetic")
    assert matched is True

    adapter = JsonlDatasetAdapter("sample_synthetic", FIXTURES_DIR / "sample_observations.jsonl")
    records = list(adapter.iter_records())
    assert len(records) == 4


def test_existing_module6_contracts_remain_unmodified():
    """11. Dataset ingestion foundation does NOT modify existing frozen message contracts."""
    from module6.registry import list_message_types, list_topics

    # Exactly 9 frozen message types registered
    types = list_message_types()
    assert len(types) == 9
    assert "DatasetEvent" not in types

    # ServiceHealth and other contracts remain frozen
    topics = list_topics()
    assert len(topics) == 9
    assert "hev.v1.service.health" in topics


# ==============================================================================
# 6. ARCHIVE INTEGRITY & MULTI-DATASET ASSURANCE (Phase 3 Extensions)
# ==============================================================================

def test_zip_archive_integrity_verification(tmp_path: Path):
    """12. verify_zip_archive_integrity checks internal member CRCs and SHA-256."""
    import zipfile

    # Create valid ZIP
    zip_path = tmp_path / "valid_test.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("test1.txt", "Hello World 1\n")
        zf.writestr("sub/test2.txt", "Hello World 2\n")

    ok, err, meta = verify_zip_archive_integrity(zip_path)
    assert ok is True
    assert err is None
    assert meta["member_count"] == 2
    assert len(meta["sha256"]) == 64
    assert meta["size_bytes"] > 0

    # Corrupt the ZIP by modifying internal byte
    corrupted_zip = tmp_path / "corrupted.zip"
    raw_bytes = bytearray(zip_path.read_bytes())
    # Modify data bytes in the middle of the file
    raw_bytes[30] ^= 0xFF
    corrupted_zip.write_bytes(bytes(raw_bytes))

    ok_bad, err_bad, meta_bad = verify_zip_archive_integrity(corrupted_zip)
    assert ok_bad is False
    assert err_bad is not None


def test_manifest_availability_and_granular_entries():
    """13. Manifest tracks all 7 updated datasets from Module 2 with granular splits."""
    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    is_valid, errors = manifest.validate()
    assert is_valid is True, f"Manifest validation failed: {errors}"

    dataset_ids = manifest.list_dataset_ids()
    assert "mot17_images_archive" in dataset_ids
    assert "mot17_labels_archive" in dataset_ids
    assert "visdrone_det_train" in dataset_ids
    assert "visdrone_det_val" in dataset_ids
    assert "visdrone_mot_train" in dataset_ids
    assert "visdrone_mot_val" in dataset_ids
    assert "osm_southern_zone" in dataset_ids

    # Check availability scan
    avail = manifest.verify_dataset_availability()
    assert "available_count" in avail
    assert "unimported_count" in avail
    assert avail["total_datasets"] >= 7
    assert avail["available_count"] >= 1  # sample_synthetic


def test_generate_dataset_manifest_entry(tmp_path: Path):
    """14. generate_dataset_manifest_entry automatically computes sizes, counts, and SHA-256."""
    test_file = tmp_path / "custom_data.bin"
    test_file.write_bytes(b"ABCDEFGHIJ" * 100)

    entry = generate_dataset_manifest_entry(
        dataset_id="custom_test_asset",
        local_path=test_file,
        dataset_name="Custom Binary Asset",
        source="Test Lab",
        license="MIT",
        split="train",
        task_type="detection",
    )

    assert entry["dataset_id"] == "custom_test_asset"
    assert entry["total_size_bytes"] == 1000
    assert len(entry["sha256"]) == 64
    assert entry["split"] == "train"
    assert entry["task_type"] == "detection"
    assert "imported_at" in entry


def test_bind_dataset_provenance():
    """15. bind_dataset_provenance produces a cryptographic binding of run_id to datasets."""
    manifest = DatasetManifest(manifest_path=MANIFEST_FILE)
    provenance = bind_dataset_provenance(
        run_id="run-exp-20261030-01",
        active_dataset_ids=["sample_synthetic", "mot17_images_archive"],
        manifest=manifest,
    )

    assert provenance["run_id"] == "run-exp-20261030-01"
    assert "bound_at" in provenance
    assert provenance["provenance_hash"].startswith("sha256:")
    assert len(provenance["active_datasets"]) == 2


def test_visdrone_dataset_adapter(tmp_path: Path):
    """16. VisDroneDatasetAdapter parses VisDrone detection and tracking annotations."""
    annot_dir = tmp_path / "annotations"
    annot_dir.mkdir()

    # Create dummy VisDrone-DET text annotation file
    det_txt = annot_dir / "0000001.txt"
    # Format: <bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>
    det_txt.write_text("100,200,50,80,0.85,4,0,0\n150,220,30,40,0.92,1,0,0\n", encoding="utf-8")

    adapter = VisDroneDatasetAdapter(
        dataset_id="visdrone_det_val",
        local_path=tmp_path,
        task_type="detection",
    )

    records = list(adapter.iter_records())
    assert len(records) == 2

    # Check record fields
    r0 = records[0]
    assert r0["bb_left"] == 100.0
    assert r0["bb_top"] == 200.0
    assert r0["category_id"] == 4
    assert r0["category_name"] == "car"
    assert r0["confidence"] == 0.85

    std = adapter.to_internal_representation(r0)
    assert std["label"] == "car"
    assert std["bbox"]["left"] == 100.0

    # Test factory handles visdrone
    factory_adapter = create_dataset_adapter("visdrone_det_val", tmp_path)
    assert isinstance(factory_adapter, VisDroneDatasetAdapter)

    # Test factory guards OSM
    osm_path = tmp_path / "southern-zone.osm.pbf"
    osm_path.write_bytes(b"OSM-PBF-DATA")
    with pytest.raises(ValueError, match="OpenStreetMap"):
        create_dataset_adapter("osm_southern_zone", osm_path)


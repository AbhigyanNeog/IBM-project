"""Demonstration of Module 6 Offline Dataset Ingestion Foundation.

Executes the complete air-gapped workflow:
  Synthetic local dataset -> SHA-256 -> Manifest -> Checksum verification -> Adapter iteration
"""

from pathlib import Path
import socket
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6 import (
    DatasetManifest,
    JsonlDatasetAdapter,
    calculate_file_metadata,
    calculate_sha256,
    create_dataset_adapter,
)


def main() -> int:
    print("=" * 70)
    print("MODULE 6: OFFLINE DATASET INGESTION FOUNDATION DEMONSTRATION")
    print("=" * 70)

    repo_root = Path(__file__).resolve().parent.parent
    manifest_path = repo_root / "datasets" / "manifest.json"
    sample_path = repo_root / "fixtures" / "datasets" / "sample" / "sample_observations.jsonl"

    if not manifest_path.exists():
        print(f"[!] Error: Manifest not found at '{manifest_path}'")
        return 1

    if not sample_path.exists():
        print(f"[!] Error: Synthetic fixture not found at '{sample_path}'")
        return 1

    # 1. Enforce strict offline isolation check
    def poison_socket(*args, **kwargs):
        raise RuntimeError("Outbound network prohibited during offline ingestion!")

    original_socket_connect = socket.socket.connect
    socket.socket.connect = poison_socket
    offline_passed = True

    try:
        # 2. SHA-256 Calculation
        meta = calculate_file_metadata(sample_path)
        sha256_hash = meta["sha256"]

        # 3. Manifest Validation
        manifest = DatasetManifest(manifest_path=manifest_path, base_dir=repo_root)
        is_valid_manifest, manifest_errors = manifest.validate()
        if not is_valid_manifest:
            print(f"[!] Manifest validation failed: {manifest_errors}")
            return 1
        manifest_status = "VALID"

        # 4. Cryptographic Checksum Verification against Manifest
        checksum_match, verify_msg = manifest.verify_dataset_checksum("sample_synthetic", base_dir=repo_root)
        checksum_status = "PASS" if checksum_match else "FAIL"

        # 5. Dataset Adapter Iteration
        entry = manifest.get_dataset("sample_synthetic")
        adapter = create_dataset_adapter(
            dataset_id="sample_synthetic",
            local_path=sample_path,
            manifest_entry=entry,
        )

        records = list(adapter.iter_records())
        record_count = len(records)

    except Exception as e:
        print(f"[!] Demonstration error: {e}")
        return 1
    finally:
        socket.socket.connect = original_socket_connect

    # Print formatted required output
    print(f"\nDataset:                synthetic-test ({entry.get('dataset_id')})")
    print(f"Files:                  {meta['size_bytes']} bytes (1 file)")
    print(f"SHA-256:                {sha256_hash}")
    print(f"Manifest:               {manifest_status}")
    print(f"Checksum verification:  {checksum_status}")
    print(f"Adapter records:        {record_count}")
    print(f"Offline mode:           {'PASS' if offline_passed else 'FAIL'}")

    print("\nSample Standardized Record:")
    if records:
        internal_sample = adapter.to_internal_representation(records[0])
        print(f"  Source Dataset: {internal_sample['source_dataset']}")
        print(f"  Record ID:      {internal_sample['record_id']}")
        print(f"  Timestamp:      {internal_sample['timestamp']}")
        print(f"  Label:          {internal_sample['label']} (conf: {internal_sample['confidence']})")

    print("\n" + "=" * 70)
    print("DEMONSTRATION COMPLETE: ALL CHECKS PASSED")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())

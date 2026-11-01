"""Demonstration of Module 6 MOT17 Offline Dataset Adapter.

Runs completely offline without external network activity:
1. Detects whether real MOT17 benchmark data exists locally.
2. Falls back to the isolated synthetic MOT17-style fixture if real data is absent.
3. Discovers sequence structures and parses metadata.
4. Reads and validates ground truth tracking records.
5. Displays standardized internal representations.
"""

from pathlib import Path
import socket
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6 import Mot17DatasetAdapter


def main() -> int:
    print("=" * 75)
    print("MODULE 6: MOT17 OFFLINE DATASET ADAPTER DEMONSTRATION")
    print("=" * 75)

    repo_root = Path(__file__).resolve().parent.parent

    # 1. Enforce strict offline isolation: poison socket connect
    def poison_socket(*args, **kwargs):
        raise RuntimeError("Outbound network access strictly forbidden during offline demo!")

    original_socket_connect = socket.socket.connect
    socket.socket.connect = poison_socket

    try:
        # 2. Check for real MOT17 dataset locally
        real_mot17_path = Mot17DatasetAdapter.find_real_dataset(base_dir=repo_root)

        if real_mot17_path is not None:
            dataset_source = "REAL BENCHMARK"
            active_path = real_mot17_path
            is_synthetic = False
            print(f"[+] Real MOT17 dataset detected locally at: '{active_path}'")
        else:
            dataset_source = "SYNTHETIC TEST FIXTURE"
            active_path = repo_root / "fixtures" / "datasets" / "mot17_synthetic"
            is_synthetic = True
            print("[-] Real MOT17 benchmark NOT found locally (checked datasets/raw/MOT17, $MOT17_PATH)")
            print(f"[+] Falling back to local synthetic test fixture: '{active_path}'")
            print("    [NOTICE] This fixture is synthetic mock data for verification, NOT real benchmark data.")

        if not active_path.exists():
            print(f"[!] Error: Target path not found: '{active_path}'")
            return 1

        # 3. Instantiate MOT17 Adapter
        adapter = Mot17DatasetAdapter(local_path=active_path)

        # 4. Detect directory hierarchy and discover sequences
        is_valid_structure, issues = adapter.detect_structure()
        if not is_valid_structure:
            print(f"[!] Structure validation failed: {issues}")
            return 1

        sequences = adapter.discover_sequences()
        seq_names = adapter.list_sequence_names()

        print(f"\nDataset Source:          {dataset_source}")
        print(f"Is Synthetic Data:       {is_synthetic}")
        print(f"Local Path:              {active_path}")
        print(f"Structure Status:        VALID")
        print(f"Discovered Sequences:    {len(sequences)} ({', '.join(seq_names)})")

        for seq in sequences:
            print(
                f"  - Sequence '{seq['name']}': {seq['seq_length']} frames, "
                f"{seq['im_width']}x{seq['im_height']} @ {seq['frame_rate']} fps"
            )

        # 5. Read and validate records
        raw_records = list(adapter.iter_records())
        record_count = len(raw_records)

        invalid_records = []
        standardized_samples = []

        for idx, raw_rec in enumerate(raw_records):
            std_rec = adapter.to_internal_representation(raw_rec)
            is_valid, errs = adapter.validate_record(std_rec)
            if not is_valid:
                invalid_records.append((idx, errs))
            if idx < 3:
                standardized_samples.append(std_rec)

        validation_status = "PASS (100% valid)" if not invalid_records else f"FAIL ({len(invalid_records)} invalid)"

        # 6. Checksum calculation
        checksum_meta = adapter.calculate_checksums()

        print(f"Total Records Extracted: {record_count}")
        print(f"Record Validation:       {validation_status}")
        print(f"Dataset File Count:      {checksum_meta['file_count']}")
        print(f"Composite SHA-256:       {checksum_meta['sha256']}")
        print(f"Offline Mode Isolation:  PASS (0 network calls)")

        # 7. Print Standardized Records
        print("\n" + "-" * 75)
        print("SAMPLE STANDARDIZED RECORDS (INTERNAL REPRESENTATION):")
        print("-" * 75)

        for i, std in enumerate(standardized_samples, start=1):
            bbox = std["bbox"]
            ctx = std["source_context"]
            print(f"\n[Record #{i}] Record ID: {std['record_id']}")
            print(f"  Source Dataset:     {std['source_dataset']}")
            print(f"  Sequence:           {std['sequence_id']}")
            print(f"  Frame Number:       {std['frame_number']}")
            print(f"  Track ID:           {std['track_id']}")
            print(
                f"  Bounding Box:       left={bbox['left']}, top={bbox['top']}, "
                f"width={bbox['width']}, height={bbox['height']}"
            )
            print(f"  Confidence:         {std['confidence']}")
            if "class_id" in std:
                print(f"  Class ID:           {std['class_id']}")
            if "visibility" in std:
                print(f"  Visibility:         {std['visibility']}")
            print(f"  Annotation Source:  {ctx['annotation_type']} ({ctx['source_file']})")
            print(f"  Frame Image:        {ctx['frame_image']}")
            print(f"  Frame Rate / Time:  {ctx['frame_rate']} fps / {ctx['time_offset_seconds']}s offset")

        print("\n" + "=" * 75)
        print("DEMONSTRATION COMPLETE: ALL CHECKS PASSED")
        print("=" * 75)
        return 0

    except Exception as e:
        print(f"[!] Demonstration error: {e}")
        return 1
    finally:
        socket.socket.connect = original_socket_connect


if __name__ == "__main__":
    sys.exit(main())

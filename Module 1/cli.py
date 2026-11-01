from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Add src to python path
current_dir = Path(__file__).resolve().parent
src_dir = current_dir / "src"
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from module1.adapters import (
    MOT17Adapter,
    MOT17LabelsAdapter,
    OpenStreetMapAdapter,
    VisDroneDETAdapter,
    VisDroneMOTAdapter,
)
from module1.config import DATA_DIR, DATASETS_DIR, EXTERNAL_DATASETS_DIR, MANIFESTS_DIR
from module1.source_registry import SourceRegistry


def get_adapter(dataset_name: str, path: Path | None = None):
    dataset_name = dataset_name.lower().replace("-", "_")

    # Locate directory
    if path is None:
        if dataset_name in {"mot17_labels", "mot17labels"}:
            path = (
                (DATASETS_DIR / "mot17_labels")
                if (DATASETS_DIR / "mot17_labels").exists()
                else (EXTERNAL_DATASETS_DIR / "MOT17Labels")
            )
        elif dataset_name in {"visdrone_det", "visdronedet"}:
            path = (
                (DATASETS_DIR / "visdrone_det_val")
                if (DATASETS_DIR / "visdrone_det_val").exists()
                else (DATASETS_DIR / "visdrone_det")
            )
        elif dataset_name in {"visdrone_mot", "visdronemot"}:
            path = (
                (DATASETS_DIR / "visdrone_mot_val")
                if (DATASETS_DIR / "visdrone_mot_val").exists()
                else (DATASETS_DIR / "visdrone_mot")
            )
        elif dataset_name in {"osm", "openstreetmap", "osm_pbf"}:
            cand = EXTERNAL_DATASETS_DIR / "southern-zone-261031.osm.pbf"
            path = cand if cand.exists() else (DATASETS_DIR / "southern-zone-261031.osm.pbf")
        elif dataset_name in {"mot17"}:
            path = (
                (DATASETS_DIR / "mot17")
                if (DATASETS_DIR / "mot17").exists()
                else (EXTERNAL_DATASETS_DIR / "MOT17")
            )

    if path is None or not Path(path).exists():
        raise FileNotFoundError(f"Could not locate dataset path for '{dataset_name}': {path}")

    if dataset_name in {"mot17_labels", "mot17labels"}:
        return MOT17LabelsAdapter(path)
    elif dataset_name in {"visdrone_det", "visdronedet"}:
        return VisDroneDETAdapter(path)
    elif dataset_name in {"visdrone_mot", "visdronemot"}:
        return VisDroneMOTAdapter(path)
    elif dataset_name in {"osm", "openstreetmap", "osm_pbf"}:
        return OpenStreetMapAdapter(path)
    elif dataset_name in {"mot17"}:
        return MOT17Adapter(path)
    else:
        raise ValueError(f"Unknown dataset adapter name: {dataset_name}")


def cmd_inventory():
    print("=" * 70)
    print("DATASET INVENTORY (Module 1 - Trusted Ingestion)")
    print("=" * 70)

    datasets = [
        ("MOT17 Labels", "mot17_labels", MOT17LabelsAdapter),
        ("VisDrone-DET (Val)", "visdrone_det", VisDroneDETAdapter),
        ("VisDrone-MOT (Val)", "visdrone_mot", VisDroneMOTAdapter),
        ("OpenStreetMap PBF", "osm", OpenStreetMapAdapter),
    ]

    for display_name, key, adapter_cls in datasets:
        try:
            adapter = get_adapter(key)
            disc = adapter.discover()
            print(f"\n[{display_name}]")
            print(f"  Path: {adapter.dataset_path}")
            for k, v in disc.items():
                if k not in {"sequences", "pairs", "files"} and not isinstance(v, list):
                    print(f"  {k}: {v}")
        except Exception as e:
            print(f"\n[{display_name}]: Not available ({e})")


def cmd_validate(args):
    adapter = get_adapter(args.dataset, Path(args.path) if args.path else None)
    print(f"Validating dataset '{args.dataset}' from {adapter.dataset_path}...")
    res = adapter.validate(sample_limit=args.sample)
    print(json.dumps(res, indent=2))


def cmd_ingest(args):
    adapter = get_adapter(args.dataset, Path(args.path) if args.path else None)
    print(f"Ingesting dataset '{args.dataset}' from {adapter.dataset_path}...")

    # Check source registration
    reg = SourceRegistry()
    src = reg.get(adapter.source_id)
    if src is None:
        print(f"Registering source '{adapter.source_id}'...")
        reg.register(
            {
                "source_id": adapter.source_id,
                "type": "video_dataset" if "mot" in args.dataset else ("geospatial_dataset" if "osm" in args.dataset else "annotation_dataset"),
                "owner": "module1",
                "permitted_purpose": "controlled Module 1 trusted dataset ingestion",
                "expected_location": "local-ibm-workspace",
                "enabled": True,
                "retention": "research-permanent",
            }
        )
    elif not src.enabled:
        print(f"Error: Source '{adapter.source_id}' is disabled in registry.")
        sys.exit(1)

    manifest = adapter.ingest(max_frames=args.max_frames, verify_checksums=not args.no_checksums)
    print("\nIngestion Completed!")
    print(f"Manifest ID: {manifest.manifest_id}")
    print(f"Status: {manifest.ingestion_status}")
    print(f"Files Processed: {manifest.total_files_processed} (Accepted: {manifest.total_files_accepted}, Rejected: {manifest.total_files_rejected})")
    print(f"Images: {manifest.total_images}, Annotations: {manifest.total_annotations}, Sequences: {manifest.total_sequences}")
    print(f"Manifest Path: {manifest.manifest_path}")


def cmd_manifest(args):
    key = args.dataset.lower().replace("-", "_")
    target = MANIFESTS_DIR / key / "manifest_latest.json"
    if not target.exists():
        # Search all manifests
        matches = list(MANIFESTS_DIR.rglob(f"*{key}*.json"))
        if matches:
            target = matches[-1]
        else:
            print(f"No manifest found for dataset '{key}' under {MANIFESTS_DIR}")
            sys.exit(1)
    print(f"Displaying {target}:")
    print(target.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Module 1 - Dataset Ingestion & Inspection CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # inventory
    subparsers.add_parser("inventory", help="Display dataset discovery and inventory summary")

    # validate
    val_p = subparsers.add_parser("validate", help="Validate a dataset format and schema")
    val_p.add_argument("dataset", choices=["mot17", "mot17_labels", "visdrone_det", "visdrone_mot", "osm"])
    val_p.add_argument("--path", default=None, help="Custom dataset directory or file path")
    val_p.add_argument("--sample", type=int, default=10, help="Max sample items to validate")

    # ingest
    ing_p = subparsers.add_parser("ingest", help="Run trusted dataset ingestion and generate manifest")
    ing_p.add_argument("dataset", choices=["mot17", "mot17_labels", "visdrone_det", "visdrone_mot", "osm"])
    ing_p.add_argument("--path", default=None, help="Custom dataset directory or file path")
    ing_p.add_argument("--max-frames", type=int, default=None, help="Limit frames to ingest")
    ing_p.add_argument("--no-checksums", action="store_true", help="Skip sha256 checksum computation")

    # manifest
    man_p = subparsers.add_parser("manifest", help="View the latest manifest for a dataset")
    man_p.add_argument("dataset", help="Dataset name e.g. mot17_labels, visdrone_det, visdrone_mot, osm")

    args = parser.parse_args()
    if args.command == "inventory":
        cmd_inventory()
    elif args.command == "validate":
        cmd_validate(args)
    elif args.command == "ingest":
        cmd_ingest(args)
    elif args.command == "manifest":
        cmd_manifest(args)


if __name__ == "__main__":
    main()


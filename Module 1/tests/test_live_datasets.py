import pytest
from pathlib import Path

from module1.adapters import (
    MOT17LabelsAdapter,
    VisDroneDETAdapter,
    VisDroneMOTAdapter,
    OpenStreetMapAdapter,
)
from module1.config import DATASETS_DIR, EXTERNAL_DATASETS_DIR


def test_live_mot17_labels_adapter():
    path = DATASETS_DIR / "mot17_labels"
    if not path.exists():
        pytest.skip("Extracted mot17_labels directory not present")

    adapter = MOT17LabelsAdapter(path)
    disc = adapter.discover()
    assert disc["total_sequences"] == 42

    val = adapter.validate(sample_limit=10)
    assert val["valid"] is True
    assert val["valid_sequences"] == 42


def test_live_visdrone_det_val_adapter():
    path = DATASETS_DIR / "visdrone_det_val"
    if not path.exists():
        pytest.skip("Extracted visdrone_det_val directory not present")

    adapter = VisDroneDETAdapter(path)
    disc = adapter.discover()
    assert disc["total_images"] == 548
    assert disc["matched_pairs"] == 548

    val = adapter.validate(sample_limit=15)
    assert val["valid"] is True


def test_live_visdrone_mot_val_adapter():
    path = DATASETS_DIR / "visdrone_mot_val"
    if not path.exists():
        pytest.skip("Extracted visdrone_mot_val directory not present")

    adapter = VisDroneMOTAdapter(path)
    disc = adapter.discover()
    assert disc["total_sequences"] == 7
    assert disc["total_frames"] == 2846

    val = adapter.validate(sample_limit=5)
    assert val["valid"] is True


def test_live_osm_pbf_adapter():
    path = EXTERNAL_DATASETS_DIR / "southern-zone-261031.osm.pbf"
    if not path.exists():
        pytest.skip("OSM PBF file not present")

    adapter = OpenStreetMapAdapter(path)
    disc = adapter.discover()
    assert disc["total_files"] == 1

    val = adapter.validate()
    assert val["valid"] is True
    assert val["results"][0]["validation"]["format"] == "OSM_PBF"


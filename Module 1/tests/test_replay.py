import shutil
from pathlib import Path

import cv2
import numpy as np

from module1.replay import run_replay


def test_replay_session_deterministic(tmp_path):
    source_id = "replay-test"
    image_dir = tmp_path / "frames"
    image_dir.mkdir()

    for idx in range(1, 4):
        array = np.zeros((50, 50, 3), dtype=np.uint8)
        array[:, :, 0] = idx * 10
        ok, payload = cv2.imencode(".jpg", array)
        assert ok
        (image_dir / f"frame_{idx:04d}.jpg").write_bytes(payload.tobytes())

    first_manifest = run_replay(source_id, image_dir, replay_rate=1)
    second_manifest = run_replay(source_id, image_dir, replay_rate=1)

    assert first_manifest["sequence_range"] == {"start": 1, "end": 3}
    assert first_manifest["checksums"] == second_manifest["checksums"]
    assert first_manifest["capture_timestamps"] == second_manifest["capture_timestamps"]

"""
Comprehensive unit and integration tests for Kinematic Tracking Feature Extraction (Phase 1).

Validates:
1. Stationary objects (zero velocity/accel, dwell time increment, is_stationary flag)
2. Constant velocity (stable velocity, near-zero acceleration, exact direction)
3. Rapid acceleration (increasing velocity, positive acceleration magnitude)
4. Multi-leg direction changes (East 0 deg -> North 90 deg -> West 180 deg -> South 270 deg)
5. Irregular timestamps (varying dt from 33ms to 250ms handled cleanly without constant FPS assumption)
6. Missing frames / coasting (acceleration spike suppression across occlusions)
7. Noise deadband (micro-jitter < 0.0025 treated as stationary)
8. Multi-camera tracker isolation (independent track state, non-colliding IDs)
9. UnitEvent schema compatibility (Module 2 -> Module 3 UnitEventPayload ingestion)
"""

import math
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from detector import Detection
from tracker import ByteTracker, TrackedObject, parse_iso_or_epoch
from schemas import UnitEvent, BoundingRegion, new_id, now_iso


def make_iso(epoch_sec: float) -> str:
    """Helper to convert epoch seconds to standard UTC ISO-8601 string."""
    dt = datetime.fromtimestamp(epoch_sec, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def test_parse_iso_or_epoch():
    """Verify timestamp parsing supports ISO strings, timestamps, and handles malformed gracefully."""
    ts_iso = "2026-11-04T12:00:00.500Z"
    epoch = parse_iso_or_epoch(ts_iso)
    assert epoch is not None
    assert isinstance(epoch, float)

    # Round trip verification
    ts_back = make_iso(epoch)
    assert ts_back == ts_iso

    # Numeric input
    assert parse_iso_or_epoch(1730721600.5) == 1730721600.5
    assert parse_iso_or_epoch("1730721600.5") == 1730721600.5

    # None and empty
    assert parse_iso_or_epoch(None) is None
    assert parse_iso_or_epoch("") is None
    assert parse_iso_or_epoch("invalid_string") is None


def test_stationary_object_dwell_and_zero_kinematics(tmp_path):
    """
    Test stationary object:
    - Velocity and acceleration stay 0.0
    - Dwell time increments with actual elapsed seconds
    - is_stationary remains True
    """
    tracker = ByteTracker(source_id="cam-stationary", state_dir=tmp_path)
    base_t = 1730721600.0  # Epoch base

    # Frame 1: Spawn stationary object at (0.45, 0.45)
    t1_iso = make_iso(base_t)
    d1 = [Detection(class_name="box", confidence=0.90, x=0.45, y=0.45, width=0.10, height=0.10)]
    tracks1 = tracker.update(d1, frame_idx=1, timestamp=t1_iso)
    assert len(tracks1) == 1
    tr = tracks1[0]
    assert tr.velocity_mag == 0.0
    assert tr.acceleration_mag == 0.0
    assert tr.dwell_seconds == 0.0
    assert tr.is_stationary is True

    # Frames 2 to 6: Object stays perfectly stationary for 5 seconds (1 sec intervals)
    for i in range(2, 7):
        curr_t = base_t + (i - 1) * 1.0
        t_iso = make_iso(curr_t)
        # Apply tiny jitter (0.001) well below noise deadband (0.0025)
        jitter = 0.001 if i % 2 == 0 else -0.001
        di = [Detection(class_name="box", confidence=0.88, x=0.45 + jitter, y=0.45, width=0.10, height=0.10)]
        tracks = tracker.update(di, frame_idx=i, timestamp=t_iso)
        assert len(tracks) == 1
        tr = tracks[0]
        assert tr.velocity_mag == 0.0
        assert tr.acceleration_mag == 0.0
        assert tr.is_stationary is True

    # At frame 6 (elapsed 5 seconds)
    assert abs(tr.duration_seconds - 5.0) < 0.01
    assert abs(tr.dwell_seconds - 5.0) < 0.01

    k_dict = tr.get_kinematics_dict()
    assert k_dict["temporal"]["dwell_seconds"] >= 4.99
    assert k_dict["temporal"]["is_stationary"] is True
    assert k_dict["velocity"]["magnitude"] == 0.0
    assert k_dict["acceleration"]["magnitude"] == 0.0


def test_constant_velocity_linear_motion(tmp_path):
    """
    Test constant velocity along +x (East):
    - Velocity magnitude stabilizes around target speed
    - Acceleration settles near zero
    - Direction is 0.0 degrees (East)
    """
    tracker = ByteTracker(source_id="cam-linear", state_dir=tmp_path)
    base_t = 1730721600.0
    fps = 20.0
    dt = 1.0 / fps
    speed = 0.20  # 0.20 normalized units per second (moves 0.01 every 0.05s)

    x_curr = 0.10
    tracks = []
    for frame_idx in range(1, 15):
        curr_t = base_t + (frame_idx - 1) * dt
        t_iso = make_iso(curr_t)
        d = [Detection(class_name="bottle", confidence=0.92, x=x_curr, y=0.50, width=0.08, height=0.12)]
        tracks = tracker.update(d, frame_idx=frame_idx, timestamp=t_iso)
        x_curr += speed * dt

    assert len(tracks) == 1
    tr = tracks[0]
    # Velocity should be near 0.20 norm_units_per_sec
    assert abs(tr.velocity_mag - 0.20) < 0.03
    # Acceleration under constant velocity should be very small (< 0.05)
    assert tr.acceleration_mag < 0.05
    # Direction should be East (0 deg)
    assert abs(tr.direction - 0.0) < 2.0 or abs(tr.direction - 360.0) < 2.0
    # Object is moving, so is_stationary should be False
    assert tr.is_stationary is False
    assert tr.dwell_seconds == 0.0


def test_rapid_acceleration_detection(tmp_path):
    """
    Test accelerating object:
    - Velocity progressively increases
    - Positive acceleration magnitude is computed and smoothed
    """
    tracker = ByteTracker(source_id="cam-accel", state_dir=tmp_path)
    base_t = 1730721600.0
    dt = 0.10  # 100 ms

    # Start slowly, then accelerate sharply along +x
    # v(t) = a * t, x(t) = 0.5 * a * t^2
    accel = 0.40  # 0.40 norm_units_per_sec^2
    x_curr = 0.10
    vel_history = []
    accel_history = []

    for frame_idx in range(1, 10):
        t_rel = (frame_idx - 1) * dt
        curr_t = base_t + t_rel
        t_iso = make_iso(curr_t)
        # Advance displacement
        x_pos = 0.10 + 0.5 * accel * (t_rel ** 2)
        d = [Detection(class_name="box", confidence=0.89, x=x_pos, y=0.40, width=0.08, height=0.08)]
        tracks = tracker.update(d, frame_idx=frame_idx, timestamp=t_iso)
        tr = tracks[0]
        vel_history.append(tr.velocity_mag)
        accel_history.append(tr.acceleration_mag)

    # Later frames must show increasing velocity and detected acceleration
    assert vel_history[-1] > vel_history[2]
    assert accel_history[-1] > 0.05


def test_multidirectional_navigation_angles(tmp_path):
    """
    Test movement in all 4 cardinal directions:
    1. East (+x, dy=0): 0 degrees
    2. North (dx=0, -y): 90 degrees (y decreases towards top in image coords)
    3. West (-x, dy=0): 180 degrees
    4. South (dx=0, +y): 270 degrees (y increases towards bottom in image coords)
    """
    tracker = ByteTracker(source_id="cam-compass", state_dir=tmp_path)
    base_t = 1730721600.0
    dt = 0.10
    f_idx = 1

    # Leg 1: Move East (+x)
    cx, cy = 0.40, 0.40
    for _ in range(4):
        t_iso = make_iso(base_t + (f_idx * dt))
        d = [Detection(class_name="chair", confidence=0.90, x=cx - 0.04, y=cy - 0.04, width=0.08, height=0.08)]
        tracks = tracker.update(d, frame_idx=f_idx, timestamp=t_iso)
        cx += 0.03
        f_idx += 1
    assert abs(tracks[0].direction - 0.0) < 5.0 or abs(tracks[0].direction - 360.0) < 5.0

    # Leg 2: Move North (cy decreases)
    for _ in range(5):
        t_iso = make_iso(base_t + (f_idx * dt))
        d = [Detection(class_name="chair", confidence=0.90, x=cx - 0.04, y=cy - 0.04, width=0.08, height=0.08)]
        tracks = tracker.update(d, frame_idx=f_idx, timestamp=t_iso)
        cy -= 0.03
        f_idx += 1
    # Bearing should be near North (90 degrees)
    assert abs(tracks[0].direction - 90.0) < 10.0

    # Leg 3: Move West (cx decreases)
    for _ in range(5):
        t_iso = make_iso(base_t + (f_idx * dt))
        d = [Detection(class_name="chair", confidence=0.90, x=cx - 0.04, y=cy - 0.04, width=0.08, height=0.08)]
        tracks = tracker.update(d, frame_idx=f_idx, timestamp=t_iso)
        cx -= 0.03
        f_idx += 1
    # Bearing should be near West (180 degrees)
    assert abs(tracks[0].direction - 180.0) < 10.0

    # Leg 4: Move South (cy increases)
    for _ in range(5):
        t_iso = make_iso(base_t + (f_idx * dt))
        d = [Detection(class_name="chair", confidence=0.90, x=cx - 0.04, y=cy - 0.04, width=0.08, height=0.08)]
        tracks = tracker.update(d, frame_idx=f_idx, timestamp=t_iso)
        cy += 0.03
        f_idx += 1
    # Bearing should be near South (270 degrees)
    assert abs(tracks[0].direction - 270.0) < 10.0


def test_irregular_timestamps_handling(tmp_path):
    """
    Test tracker with irregular frame delivery intervals:
    dt varies: 33ms, 120ms, 45ms, 250ms
    Kinematic calculations must scale with dt, not constant frame steps.
    """
    tracker = ByteTracker(source_id="cam-irregular", state_dir=tmp_path)
    base_t = 1730721600.0
    intervals = [0.033, 0.120, 0.045, 0.250, 0.060]

    curr_t = base_t
    curr_x = 0.10
    constant_velocity = 0.30  # norm_units_per_sec

    # Spawn
    t_iso = make_iso(curr_t)
    d = [Detection(class_name="bottle", confidence=0.88, x=curr_x, y=0.30, width=0.06, height=0.10)]
    tracker.update(d, frame_idx=1, timestamp=t_iso)

    # Ingest frames at varying intervals
    for idx, dt in enumerate(intervals, start=2):
        curr_t += dt
        curr_x += constant_velocity * dt  # Displacement matches actual elapsed time
        t_iso = make_iso(curr_t)
        d = [Detection(class_name="bottle", confidence=0.88, x=curr_x, y=0.30, width=0.06, height=0.10)]
        tracks = tracker.update(d, frame_idx=idx, timestamp=t_iso)
        tr = tracks[0]
        # Velocity must remain steady around 0.30 despite varying dt
        assert abs(tr.velocity_mag - 0.30) < 0.05


def test_missing_frames_coasting_and_acceleration_reset(tmp_path):
    """
    Test track coasting over dropped/missing frames:
    When track re-emerges after occlusion, acceleration spike is safely suppressed.
    """
    tracker = ByteTracker(source_id="cam-occlusion", max_misses=5, state_dir=tmp_path)
    base_t = 1730721600.0

    # Frame 1: Detected
    d1 = [Detection(class_name="box", confidence=0.90, x=0.20, y=0.20, width=0.10, height=0.10)]
    t1 = tracker.update(d1, frame_idx=1, timestamp=make_iso(base_t))
    track_id = t1[0].track_id

    # Frame 2: Moving
    d2 = [Detection(class_name="box", confidence=0.90, x=0.22, y=0.20, width=0.10, height=0.10)]
    t2 = tracker.update(d2, frame_idx=2, timestamp=make_iso(base_t + 0.10))
    assert t2[0].track_id == track_id

    # Frames 3 & 4: Occluded (empty detections)
    t3 = tracker.update([], frame_idx=3, timestamp=make_iso(base_t + 0.20))
    assert len(t3) == 0
    assert tracker.tracked_objects[0].misses == 1

    t4 = tracker.update([], frame_idx=4, timestamp=make_iso(base_t + 0.30))
    assert len(t4) == 0
    assert tracker.tracked_objects[0].misses == 2

    # Frame 5: Re-acquired
    d5 = [Detection(class_name="box", confidence=0.88, x=0.28, y=0.20, width=0.10, height=0.10)]
    t5 = tracker.update(d5, frame_idx=5, timestamp=make_iso(base_t + 0.40))
    assert len(t5) == 1
    tr = t5[0]
    assert tr.track_id == track_id
    assert tr.misses == 0
    # Acceleration derivative should be safely zeroed after coasting recovery
    assert tr.acceleration_mag == 0.0
    assert tr.ax == 0.0
    assert tr.ay == 0.0


def test_multicamera_tracker_isolation(tmp_path):
    """
    Verify independent tracker instances across different cameras:
    Track IDs do not collide, and kinematics are completely isolated.
    """
    tracker_cam1 = ByteTracker(source_id="laptop-webcam-01", state_dir=tmp_path)
    tracker_cam2 = ByteTracker(source_id="phone-cam-01", state_dir=tmp_path)

    base_t = 1730721600.0

    # Cam 1 object is stationary at (0.2, 0.2)
    d1 = [Detection(class_name="bottle", confidence=0.90, x=0.20, y=0.20, width=0.08, height=0.12)]
    tr1 = tracker_cam1.update(d1, frame_idx=1, timestamp=make_iso(base_t))

    # Cam 2 object is moving at (0.6, 0.6)
    d2 = [Detection(class_name="bottle", confidence=0.90, x=0.60, y=0.60, width=0.08, height=0.12)]
    tr2 = tracker_cam2.update(d2, frame_idx=1, timestamp=make_iso(base_t))

    assert tr1[0].track_id.startswith("laptop-webcam-01")
    assert tr2[0].track_id.startswith("phone-cam-01")
    assert tr1[0].track_id != tr2[0].track_id

    # Frame 2
    d1_f2 = [Detection(class_name="bottle", confidence=0.90, x=0.20, y=0.20, width=0.08, height=0.12)]
    tr1_f2 = tracker_cam1.update(d1_f2, frame_idx=2, timestamp=make_iso(base_t + 0.10))

    d2_f2 = [Detection(class_name="bottle", confidence=0.90, x=0.70, y=0.60, width=0.08, height=0.12)]
    tr2_f2 = tracker_cam2.update(d2_f2, frame_idx=2, timestamp=make_iso(base_t + 0.10))

    # Cam 1 must remain stationary
    assert tr1_f2[0].velocity_mag == 0.0
    assert tr1_f2[0].is_stationary is True

    # Cam 2 must show movement
    assert tr2_f2[0].velocity_mag > 0.50
    assert tr2_f2[0].is_stationary is False


def test_unit_event_kinematics_module3_contract_compatibility(tmp_path):
    """
    Verify UnitEvent serialization and Module 3 ingestion:
    1. Produces schema-compliant UnitEvent with attributes['kinematics']
    2. Can be parsed directly into Module 3's UnitEventPayload
    """
    tracker = ByteTracker(source_id="cam-contract-test", state_dir=tmp_path)
    base_t = 1730721600.0

    d1 = [Detection(class_name="bottle", confidence=0.91, x=0.30, y=0.40, width=0.10, height=0.15)]
    tracker.update(d1, frame_idx=1, timestamp=make_iso(base_t))

    d2 = [Detection(class_name="bottle", confidence=0.91, x=0.35, y=0.40, width=0.10, height=0.15)]
    tracks = tracker.update(d2, frame_idx=2, timestamp=make_iso(base_t + 0.10))
    tr = tracks[0]

    # Build UnitEvent as done in pipeline.py and live_consumer.py
    kin_dict = tr.get_kinematics_dict()
    ue = UnitEvent(
        parent_frame_id=new_id(),
        source_id="cam-contract-test",
        model_id="yolov8n:0.35:cpu",
        model_hash="sha256:" + "a" * 64,
        **{"class": tr.class_name},
        track_id=tr.track_id,
        confidence=tr.confidence,
        region=BoundingRegion(x=tr.x, y=tr.y, width=tr.width, height=tr.height),
        position={"center_x": round(tr.center_x, 4), "center_y": round(tr.center_y, 4)},
        velocity=round(tr.velocity_mag, 4),
        direction=round(tr.direction, 2),
        track_history=tr.history,
        observed_at=now_iso(),
        attributes={
            "kinematics": kin_dict,
        },
    )

    payload = ue.model_dump(by_alias=True)
    assert "attributes" in payload
    assert "kinematics" in payload["attributes"]

    k = payload["attributes"]["kinematics"]
    assert k["track_id"] == tr.track_id
    assert k["source_id"] == "cam-contract-test"
    assert "velocity" in k
    assert k["velocity"]["unit"] == "norm_units_per_sec"
    assert "acceleration" in k
    assert k["acceleration"]["unit"] == "norm_units_per_sec2"
    assert "direction" in k
    assert k["direction"]["convention"] == "0_deg_east_90_deg_north"
    assert "temporal" in k
    assert "trajectory" in k

    # Module 3 UnitEventPayload ingestion test
    # Import Module 3 model directly to verify cross-module contract
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Module-3" / "src"))
    from models import UnitEventPayload

    m3_event = UnitEventPayload.model_validate(payload)
    assert m3_event.track_id == tr.track_id
    assert m3_event.class_name == "bottle"
    assert "kinematics" in m3_event.attributes
    assert m3_event.attributes["kinematics"]["velocity"]["magnitude"] == k["velocity"]["magnitude"]


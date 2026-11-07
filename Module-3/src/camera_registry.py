"""
Authoritative Camera Calibration & Pose Registry for Module 3.

Manages physical deployment parameters, intrinsics, extrinsics, and dynamic telemetry
for both fixed surveillance/workstation cameras and mobile field/UAV streams.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("camera_registry")

DEFAULT_CALIBRATION_FILE = Path(__file__).resolve().parent.parent / "data" / "camera_calibration.json"


@dataclass
class CameraCalibration:
    """
    Physical optical and geodetic calibration parameters for a camera sensor.
    """
    source_id: str
    camera_name: str
    latitude: float
    longitude: float
    altitude: float = 0.0                      # Meters ASL (Above Sea Level)
    mounting_height_m: float = 1.5             # Height above local ground surface (H > 0)
    heading_deg: float = 0.0                   # Compass heading in [0, 360) deg (0 = North, 90 = East)
    pitch_deg: float = 15.0                    # Depression tilt angle below horizontal [0, 90] deg
    roll_deg: float = 0.0                      # Bank angle around optical axis [-180, 180] deg
    hfov_deg: float = 78.0                     # Horizontal field of view in degrees (0, 180)
    vfov_deg: Optional[float] = None           # Vertical field of view (derived if None)
    frame_width: int = 1920                    # Native or capture frame width in pixels
    frame_height: int = 1080                   # Native or capture frame height in pixels
    camera_type: str = "fixed_workstation"     # fixed_workstation, mobile_handheld, aerial_uav
    max_range_m: float = 100.0                 # Max reliable ground-projection distance cutoff
    calibration_status: str = "calibrated"     # calibrated, estimated, unverified
    gps_accuracy_m: float = 2.0                # Base GPS horizontal uncertainty in meters
    notes: Optional[str] = None

    def __post_init__(self):
        # Validate critical geometric properties
        if not (-90.0 <= self.latitude <= 90.0):
            raise ValueError(f"Invalid latitude {self.latitude}; must be in [-90, 90]")
        if not (-180.0 <= self.longitude <= 180.0):
            raise ValueError(f"Invalid longitude {self.longitude}; must be in [-180, 180]")
        if self.mounting_height_m <= 0.0:
            raise ValueError(f"Mounting height {self.mounting_height_m}m must be strictly positive (H > 0)")
        if not (0.0 < self.hfov_deg < 180.0):
            raise ValueError(f"Invalid HFOV {self.hfov_deg} deg; must be in (0, 180)")
        if self.vfov_deg is not None and not (0.0 < self.vfov_deg < 180.0):
            raise ValueError(f"Invalid VFOV {self.vfov_deg} deg; must be in (0, 180)")

        # Normalize angles
        self.heading_deg = self.heading_deg % 360.0
        self.pitch_deg = max(0.0, min(89.9, self.pitch_deg))

        # Derive VFOV if not explicitly provided
        if self.vfov_deg is None and self.frame_width > 0 and self.frame_height > 0:
            import math
            aspect = float(self.frame_height) / float(self.frame_width)
            hfov_rad = math.radians(self.hfov_deg)
            vfov_rad = 2.0 * math.atan(aspect * math.tan(hfov_rad / 2.0))
            self.vfov_deg = round(math.degrees(vfov_rad), 2)

    def to_dict(self) -> dict:
        return asdict(self)


class CameraRegistry:
    """
    In-memory and file-persisted registry of camera calibrations.
    """

    def __init__(self, calibration_file: Optional[Path | str] = None):
        self.calibration_file = Path(calibration_file) if calibration_file else DEFAULT_CALIBRATION_FILE
        self._cameras: Dict[str, CameraCalibration] = {}
        self.load()

    def load(self) -> None:
        """Loads camera calibrations from JSON file if it exists."""
        if not self.calibration_file.exists():
            logger.info("Camera calibration file %s not found. Initializing empty.", self.calibration_file)
            return

        try:
            data = json.loads(self.calibration_file.read_text(encoding="utf-8"))
            cameras_data = data.get("cameras", []) if isinstance(data, dict) else data
            for entry in cameras_data:
                try:
                    cal = CameraCalibration(**entry)
                    self._cameras[cal.source_id] = cal
                except Exception as ex:
                    logger.warning("Failed to parse camera calibration entry %s: %s", entry.get("source_id"), ex)
            logger.info("Loaded %d calibrated cameras from %s", len(self._cameras), self.calibration_file)
        except Exception as exc:
            logger.error("Error reading camera calibration file %s: %s", self.calibration_file, exc)

    def persist(self) -> None:
        """Saves all currently registered calibrations to disk."""
        self.calibration_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": "1.0.0",
            "cameras": [c.to_dict() for c in self._cameras.values()]
        }
        self.calibration_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get(self, source_id: str) -> Optional[CameraCalibration]:
        """Retrieves camera calibration for the specified source_id."""
        return self._cameras.get(source_id)

    def list_all(self) -> List[CameraCalibration]:
        """Lists all registered camera calibrations."""
        return list(self._cameras.values())

    def register(self, calibration: CameraCalibration, persist: bool = True) -> CameraCalibration:
        """Registers or updates a camera calibration profile."""
        self._cameras[calibration.source_id] = calibration
        if persist:
            try:
                self.persist()
            except Exception as e:
                logger.warning("Could not persist camera registry update: %s", e)
        return calibration

    def register_dict(self, data: dict, persist: bool = True) -> CameraCalibration:
        """Instantiates and registers a CameraCalibration from a raw dictionary."""
        cal = CameraCalibration(**data)
        return self.register(cal, persist=persist)

    def remove(self, source_id: str, persist: bool = True) -> bool:
        """Removes a camera calibration profile."""
        if source_id in self._cameras:
            del self._cameras[source_id]
            if persist:
                try:
                    self.persist()
                except Exception:
                    pass
            return True
        return False


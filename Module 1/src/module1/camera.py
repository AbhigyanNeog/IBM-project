from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

import cv2
import numpy as np


@dataclass
class Camera:
    camera_id: str
    name: str
    location: str = "unknown"
    is_active: bool = True
    device_index: int = 0

    def status(self) -> str:
        return "active" if self.is_active else "inactive"

    def check_hardware_available(self) -> bool:
        """Probes whether a physical video capture device is connected and readable."""
        cap = cv2.VideoCapture(self.device_index)
        if not cap.isOpened():
            return False
        ret, frame = cap.read()
        cap.release()
        return ret and frame is not None

    def capture_frame(self) -> tuple[bool, np.ndarray | None, str | None]:
        """Captures a single frame from the live video capture device."""
        if not self.is_active:
            return False, None, "Camera device is configured inactive"
        cap = cv2.VideoCapture(self.device_index)
        if not cap.isOpened():
            return False, None, f"Could not open camera device {self.device_index}"
        ret, frame = cap.read()
        cap.release()
        if not ret or frame is None:
            return False, None, "Failed to read frame from camera device"
        return True, frame, None

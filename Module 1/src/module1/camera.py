from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Camera:
    camera_id: str
    name: str
    location: str = "unknown"
    is_active: bool = True

    def status(self) -> str:
        return "active" if self.is_active else "inactive"

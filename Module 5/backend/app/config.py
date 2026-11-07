"""Application configuration for Module 5.

All thresholds and external parameters are configurable via environment variables
and marked as pending team confirmation.
"""

import os
from pathlib import Path
from typing import List
from pydantic import BaseModel, Field

# Base repository root directory (with container-safe fallback)
_parents = Path(__file__).resolve().parents
_REPO_ROOT = _parents[3] if len(_parents) > 3 else Path("/upstream")


class Settings(BaseModel):
    """Configuration settings for Module 5 Backend."""

    # Service Bindings
    HOST: str = Field(default_factory=lambda: os.getenv("HOST", "127.0.0.1"))
    PORT: int = Field(default_factory=lambda: int(os.getenv("PORT", "8005")))
    DEBUG: bool = Field(default_factory=lambda: os.getenv("DEBUG", "false").lower() in ("true", "1"))

    # CORS settings - restrict to local frontend dev servers
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4200",  # Preserved Angular dev server if run
        "http://127.0.0.1:4200",
    ]

    # Operational Profile: 'offline' (air-gapped) or 'cloud'
    OPERATIONAL_MODE: str = Field(default_factory=lambda: os.getenv("OPERATIONAL_MODE", "offline"))

    # Freshness Thresholds (Configurable - Pending confirmation from Students 1, 2, 3)
    STALENESS_DEGRADED_SECONDS: float = Field(
        default_factory=lambda: float(os.getenv("STALENESS_DEGRADED_SECONDS", "10.0"))
    )
    STALENESS_OFFLINE_SECONDS: float = Field(
        default_factory=lambda: float(os.getenv("STALENESS_OFFLINE_SECONDS", "30.0"))
    )

    # NATS Integration Configuration (INACTIVE - Pending Student 6 contract)
    NATS_URL: str = Field(default_factory=lambda: os.getenv("NATS_URL", "nats://127.0.0.1:4222"))
    NATS_STREAM_NAME: str = Field(default_factory=lambda: os.getenv("NATS_STREAM_NAME", "HEV_STREAM"))
    NATS_ENABLED: bool = False  # Disabled until contracts are verified

    # Client WebSocket Management
    WS_HEARTBEAT_INTERVAL_SECONDS: float = Field(
        default_factory=lambda: float(os.getenv("WS_HEARTBEAT_INTERVAL_SECONDS", "5.0"))
    )
    WS_MAX_BUFFERED_DELTAS: int = Field(
        default_factory=lambda: int(os.getenv("WS_MAX_BUFFERED_DELTAS", "200"))
    )

    # Upstream Modules 1–4 Configuration
    MODULE1_DIR: str = Field(
        default_factory=lambda: os.getenv("MODULE1_DIR", str(_REPO_ROOT / "Module 1"))
    )
    MODULE2_URL: str = Field(
        default_factory=lambda: os.getenv("MODULE2_URL", "http://127.0.0.1:8002")
    )
    MODULE2_DIR: str = Field(
        default_factory=lambda: os.getenv("MODULE2_DIR", str(_REPO_ROOT / "Module 2"))
    )
    MODULE3_URL: str = Field(
        default_factory=lambda: os.getenv("MODULE3_URL", "http://127.0.0.1:8003")
    )
    MODULE3_DIR: str = Field(
        default_factory=lambda: os.getenv("MODULE3_DIR", str(_REPO_ROOT / "Module-3"))
    )
    MODULE4_URL: str = Field(
        default_factory=lambda: os.getenv("MODULE4_URL", "http://127.0.0.1:8004")
    )
    MODULE4_DIR: str = Field(
        default_factory=lambda: os.getenv("MODULE4_DIR", str(_REPO_ROOT / "Module 4"))
    )
    MODULE4_API_KEY: str = Field(
        default_factory=lambda: os.getenv("MODULE4_API_KEY", "")
    )
    GATEWAY_URL: str = Field(
        default_factory=lambda: os.getenv("GATEWAY_URL", "http://gateway:8000" if os.path.exists("/.dockerenv") else "")
    )
    UPSTREAM_POLL_INTERVAL_SECONDS: float = Field(
        default_factory=lambda: float(os.getenv("UPSTREAM_POLL_INTERVAL_SECONDS", "10.0"))
    )


settings = Settings()

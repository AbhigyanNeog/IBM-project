"""Application configuration for Module 5.

All thresholds and external parameters are configurable via environment variables
and marked as pending team confirmation.
"""

import os
from typing import List
from pydantic import BaseModel, Field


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
    # Default values are conservative placeholders; do not treat as final without team signoff.
    STALENESS_DEGRADED_SECONDS: float = Field(
        default_factory=lambda: float(os.getenv("STALENESS_DEGRADED_SECONDS", "10.0"))
    )
    STALENESS_OFFLINE_SECONDS: float = Field(
        default_factory=lambda: float(os.getenv("STALENESS_OFFLINE_SECONDS", "30.0"))
    )

    # NATS Integration Configuration (INACTIVE in Phase 1 - Pending Student 6 contract)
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


settings = Settings()

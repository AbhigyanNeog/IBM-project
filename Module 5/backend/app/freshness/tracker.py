"""Freshness and staleness evaluation tracker.

Applies configurable time windows to evaluate whether an entity or heartbeat is
FRESH, DEGRADED, or STALE without hard-coded assumptions.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class FreshnessLevel(str, Enum):
    """Categorical freshness states."""
    FRESH = "FRESH"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class FreshnessTracker:
    """Evaluates time offsets against configurable threshold windows."""

    def __init__(
        self,
        degraded_threshold_seconds: float = 10.0,
        offline_threshold_seconds: float = 30.0,
    ) -> None:
        self.degraded_threshold = degraded_threshold_seconds
        self.offline_threshold = offline_threshold_seconds

    def evaluate(self, last_observed_iso: Optional[str], current_time_iso: Optional[str] = None) -> FreshnessLevel:
        """Determines the freshness level of an observation timestamp."""
        if not last_observed_iso:
            return FreshnessLevel.UNKNOWN

        try:
            # Parse timestamps as ISO 8601 UTC
            observed_dt = datetime.fromisoformat(last_observed_iso.replace("Z", "+00:00"))
            if current_time_iso:
                now_dt = datetime.fromisoformat(current_time_iso.replace("Z", "+00:00"))
            else:
                now_dt = datetime.now(timezone.utc)

            age_seconds = (now_dt - observed_dt).total_seconds()

            if age_seconds < 0:
                # Slight clock skew tolerance
                return FreshnessLevel.FRESH

            if age_seconds <= self.degraded_threshold:
                return FreshnessLevel.FRESH
            elif age_seconds <= self.offline_threshold:
                return FreshnessLevel.DEGRADED
            else:
                return FreshnessLevel.STALE

        except Exception:
            return FreshnessLevel.UNKNOWN


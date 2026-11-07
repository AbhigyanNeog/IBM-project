"""
Temporal False-Positive Gating & Track Hysteresis Filter for NEXORA Module 3.

Filters raw single-frame or transient kinematic anomaly spikes to prevent false
alarms caused by:
  1. Instantaneous YOLOv8 bounding box jitter or dimension fluctuations.
  2. ByteTrack track-ID recoveries or spatial assignment jumps.
  3. Stationary objects with zero velocity falsely triggering anomaly models.
  4. Transient sensor noise during camera auto-focus or lighting shifts.

Configurable Gating Rules:
  - Minimum Track Duration: Track must be observed for at least T_min (default 2.0s)
    before being eligible for confirmed anomaly escalation.
  - Consecutive Window Filter: Anomaly score must exceed threshold for at least
    K_consecutive consecutive observations (default 3 windows).
  - Coasting & Occlusion Grace: Missing frames within T_coast (default 1.0s) preserve
    consecutive counter rather than resetting state.
  - Stationary Object Suppression: Stationary tracks (is_stationary=True) are
    inhibited from generating kinematic movement anomalies.
  - Multi-Camera Isolation: Independent tracking state per camera source_id.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("temporal_gating")


@dataclass
class TrackTemporalState:
    track_id: str
    source_id: str
    first_seen_epoch: float
    last_seen_epoch: float
    consecutive_anomalies: int = 0
    total_observations: int = 0
    is_confirmed: bool = False
    confirmed_at_epoch: Optional[float] = None
    recent_scores: List[float] = field(default_factory=list)


@dataclass
class GatedAnomalyDecision:
    track_id: str
    source_id: str
    raw_score: float
    is_confirmed_anomaly: bool
    gating_status: str  # "CONFIRMED", "SUPPRESSED_TOO_SHORT", "SUPPRESSED_CONSECUTIVE_LOW", "SUPPRESSED_STATIONARY", "NOMINAL"
    consecutive_count: int
    duration_seconds: float
    explanation: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "track_id": self.track_id,
            "source_id": self.source_id,
            "raw_score": round(self.raw_score, 4),
            "is_confirmed_anomaly": self.is_confirmed_anomaly,
            "gating_status": self.gating_status,
            "consecutive_count": self.consecutive_count,
            "duration_seconds": round(self.duration_seconds, 3),
            "explanation": self.explanation,
        }


class TemporalAnomalyFilter:
    """
    Stateful temporal hysteresis filter applied across sequential observations.
    """

    def __init__(
        self,
        min_duration_seconds: float = 2.0,
        consecutive_anomalies_required: int = 3,
        anomaly_threshold: float = 0.60,
        max_coast_seconds: float = 1.0,
        max_score_history: int = 10,
    ):
        self.min_duration_seconds = float(min_duration_seconds)
        self.consecutive_anomalies_required = int(consecutive_anomalies_required)
        self.anomaly_threshold = float(anomaly_threshold)
        self.max_coast_seconds = float(max_coast_seconds)
        self.max_score_history = int(max_score_history)

        # per_source_state: {source_id: {track_id: TrackTemporalState}}
        self._sources: Dict[str, Dict[str, TrackTemporalState]] = {}

    def reset_source(self, source_id: str) -> None:
        """Clears all tracking states for a specific camera (e.g. on reconnect)."""
        if source_id in self._sources:
            logger.info("Resetting temporal gating filter for source %s", source_id)
            del self._sources[source_id]

    def reset_track(self, source_id: str, track_id: str) -> None:
        """Removes a specific track from state."""
        if source_id in self._sources and track_id in self._sources[source_id]:
            del self._sources[source_id][track_id]

    def purge_stale_tracks(self, current_epoch: float, max_age_seconds: float = 10.0) -> int:
        """Cleans up tracks that have not been seen for more than max_age_seconds."""
        purged = 0
        for s_id, tracks in list(self._sources.items()):
            for t_id, st in list(tracks.items()):
                if (current_epoch - st.last_seen_epoch) > max_age_seconds:
                    del tracks[t_id]
                    purged += 1
            if not tracks:
                del self._sources[s_id]
        return purged

    def evaluate(
        self,
        source_id: str,
        track_id: str,
        epoch_seconds: Optional[float],
        raw_anomaly_score: float,
        is_stationary: bool = False,
    ) -> GatedAnomalyDecision:
        """
        Evaluates a raw model anomaly score against temporal hysteresis rules.
        """
        now = epoch_seconds if epoch_seconds is not None else time.time()
        score = float(raw_anomaly_score)

        if source_id not in self._sources:
            self._sources[source_id] = {}

        source_tracks = self._sources[source_id]

        if track_id not in source_tracks:
            # First observation of this track
            state = TrackTemporalState(
                track_id=track_id,
                source_id=source_id,
                first_seen_epoch=now,
                last_seen_epoch=now,
                consecutive_anomalies=1 if score >= self.anomaly_threshold else 0,
                total_observations=1,
                recent_scores=[score],
            )
            source_tracks[track_id] = state
        else:
            state = source_tracks[track_id]
            dt = now - state.last_seen_epoch
            state.last_seen_epoch = now
            state.total_observations += 1
            state.recent_scores.append(score)
            if len(state.recent_scores) > self.max_score_history:
                state.recent_scores.pop(0)

            # Check for excessive coast gap (track dropped and recovered after long gap)
            if dt > self.max_coast_seconds:
                # Interrupted tracking: reset consecutive counter to prevent stale accumulation
                state.consecutive_anomalies = 1 if score >= self.anomaly_threshold else 0
            else:
                if score >= self.anomaly_threshold:
                    state.consecutive_anomalies += 1
                else:
                    state.consecutive_anomalies = 0

        duration = max(0.0, state.last_seen_epoch - state.first_seen_epoch)

        # 1. Stationary suppression
        if is_stationary:
            return GatedAnomalyDecision(
                track_id=track_id,
                source_id=source_id,
                raw_score=score,
                is_confirmed_anomaly=False,
                gating_status="SUPPRESSED_STATIONARY",
                consecutive_count=state.consecutive_anomalies,
                duration_seconds=duration,
                explanation="Track is stationary (zero velocity); kinematic movement anomaly suppressed.",
            )

        # 2. Score below threshold
        if score < self.anomaly_threshold:
            state.is_confirmed = False
            return GatedAnomalyDecision(
                track_id=track_id,
                source_id=source_id,
                raw_score=score,
                is_confirmed_anomaly=False,
                gating_status="NOMINAL",
                consecutive_count=0,
                duration_seconds=duration,
                explanation="Raw anomaly score is below threshold.",
            )

        # 3. Track duration too short (protects against single-frame flicker / new ID spawn)
        if duration < self.min_duration_seconds:
            return GatedAnomalyDecision(
                track_id=track_id,
                source_id=source_id,
                raw_score=score,
                is_confirmed_anomaly=False,
                gating_status="SUPPRESSED_TOO_SHORT",
                consecutive_count=state.consecutive_anomalies,
                duration_seconds=duration,
                explanation=(
                    f"Anomaly score {score:.2f} exceeds threshold, but track duration "
                    f"({duration:.2f}s) is below required minimum ({self.min_duration_seconds:.1f}s)."
                ),
            )

        # 4. Consecutive window gating
        if state.consecutive_anomalies < self.consecutive_anomalies_required:
            return GatedAnomalyDecision(
                track_id=track_id,
                source_id=source_id,
                raw_score=score,
                is_confirmed_anomaly=False,
                gating_status="SUPPRESSED_CONSECUTIVE_LOW",
                consecutive_count=state.consecutive_anomalies,
                duration_seconds=duration,
                explanation=(
                    f"Consecutive anomaly count ({state.consecutive_anomalies}) is below "
                    f"required threshold ({self.consecutive_anomalies_required})."
                ),
            )

        # 5. Confirmed anomaly passed all gates!
        state.is_confirmed = True
        if state.confirmed_at_epoch is None:
            state.confirmed_at_epoch = now

        return GatedAnomalyDecision(
            track_id=track_id,
            source_id=source_id,
            raw_score=score,
            is_confirmed_anomaly=True,
            gating_status="CONFIRMED",
            consecutive_count=state.consecutive_anomalies,
            duration_seconds=duration,
            explanation=(
                f"Sustained behavioral anomaly confirmed: score={score:.2f} for "
                f"{state.consecutive_anomalies} consecutive windows over {duration:.1f}s track duration."
            ),
        )


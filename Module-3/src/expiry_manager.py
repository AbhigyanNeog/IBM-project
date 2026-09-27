import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import DomainAlertPayload, AlertStatus, SourceHealthPayload, HealthState
    from .config import config
    from .entity_matcher import parse_iso_utc
except (ImportError, ValueError):
    from src.models import DomainAlertPayload, AlertStatus, SourceHealthPayload, HealthState
    from src.config import config
    from src.entity_matcher import parse_iso_utc


class ExpiryManager:
    def __init__(self, ttl_seconds: Optional[float] = None):
        self.ttl_seconds = ttl_seconds or config.alert_ttl_seconds
        self.active_alerts: Dict[str, DomainAlertPayload] = {}  # alert_id -> alert

    def register_alert(self, alert: DomainAlertPayload):
        """Stores or updates active alert."""
        self.active_alerts[alert.alert_id] = alert

    def compute_valid_until(self, from_time: Optional[datetime] = None) -> str:
        """Returns ISO 8601 UTC timestamp for alert expiration."""
        base = from_time or datetime.now(timezone.utc)
        valid_until_dt = base + timedelta(seconds=self.ttl_seconds)
        return valid_until_dt.isoformat().replace("+00:00", "Z")

    def prune_and_expire(self, current_time: Optional[datetime] = None) -> List[DomainAlertPayload]:
        """
        Scans all active alerts; marks and returns expired alerts.
        """
        now = current_time or datetime.now(timezone.utc)
        expired_alerts = []

        for alert_id, alert in list(self.active_alerts.items()):
            valid_until_dt = parse_iso_utc(alert.valid_until)
            if now > valid_until_dt and alert.status == AlertStatus.ACTIVE:
                alert.status = AlertStatus.EXPIRED
                expired_alerts.append(alert)
                del self.active_alerts[alert_id]

        return expired_alerts

    def handle_source_degradation(
        self,
        health: SourceHealthPayload,
        current_time: Optional[datetime] = None
    ) -> List[DomainAlertPayload]:
        """
        When a camera disconnects or degrades, updates active alerts that relied on it.
        """
        if health.state in [HealthState.HEALTHY]:
            return []

        now = current_time or datetime.now(timezone.utc)
        affected_alerts = []

        for alert_id, alert in list(self.active_alerts.items()):
            if health.source_id in alert.participating_sources and alert.status == AlertStatus.ACTIVE:
                # Downgrade alert
                alert.status = AlertStatus.DOWNGRADED
                # Reduce confidence by 35%
                alert.confidence = max(0.10, round(alert.confidence * 0.65, 4))
                alert.missing_evidence.append(
                    f"Supporting source {health.source_id} entered state {health.state.value} ({health.reason})"
                )
                alert.explanation += f" [NOTICE: Downgraded due to {health.source_id} {health.state.value}]."
                # Recompute evidence hash
                alert.evidence_hash = DomainAlertPayload.calculate_evidence_hash(
                    alert.supporting_event_ids,
                    alert.contradicting_event_ids,
                    alert.risk_score,
                    alert.confidence
                )
                affected_alerts.append(alert)

        return affected_alerts

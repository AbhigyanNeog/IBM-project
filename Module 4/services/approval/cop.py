"""Central Operational Picture (COP) Read-Only Query Service and Data Model.

Module 4 — Central AI & Human Approval Service.

Consolidates structured information already verified and persisted in Module 4
into deeply immutable, queryable operational snapshots.

CRITICAL INVARIANTS:
- Strict non-execution: proposals only, no operational actuation.
- Strict read-only: queries never mutate stored state or append audit entries.
- Backend symmetry: functions identically with InMemoryApprovalStorage and SQLiteApprovalStorage.
- Deep immutability: all collections are tuples; nested mappings use MappingProxyType.
- Authoritative risk hierarchy: CRITICAL (4) > HIGH (3) > MEDIUM (2) > LOW (1).
- Audit integrity: respects Phase 3 quarantine safeguards and reports QUARANTINED on ledger corruption.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Iterable, Optional, Sequence, Union

from services.approval.audit import verify_audit_ledger
from services.approval.auth import RISK_HIERARCHY
from services.approval.contracts import (
    ApprovalDecision,
    DomainAlert,
    EventEnvelope,
    Recommendation,
    RecommendationStatus,
)
from services.approval.evidence import compute_evidence_hash
from services.approval.invalidation import InvalidationRecord
from services.approval.storage import ApprovalStorageProtocol


def _current_iso_timestamp() -> str:
    """Generate current UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(timestamp_str: str) -> datetime:
    """Parse ISO-8601 timestamp string into timezone-aware datetime."""
    return datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))


def _evaluate_is_expired(valid_until_iso: str, ref_dt: datetime) -> bool:
    """Evaluate expiration deterministically without mutating storage."""
    try:
        dt = _parse_iso(valid_until_iso)
        return ref_dt > dt
    except Exception:
        return False


def _get_max_risk_level(risk_levels: Iterable[str]) -> str:
    """Return highest risk level based on Module 4's authoritative RISK_HIERARCHY."""
    clean = [r.upper() for r in risk_levels if r]
    if not clean:
        return "UNKNOWN"
    return max(clean, key=lambda r: RISK_HIERARCHY.get(r, 0))


def _to_immutable_mapping(data: Optional[dict[str, Any]]) -> Optional[MappingProxyType[str, Any]]:
    """Convert a dictionary to an immutable MappingProxyType recursively."""
    if data is None:
        return None
    converted = {}
    for k, v in data.items():
        if isinstance(v, dict):
            converted[k] = _to_immutable_mapping(v)
        elif isinstance(v, list):
            converted[k] = tuple(v)
        else:
            converted[k] = v
    return MappingProxyType(converted)


def _unwrap_immutable(val: Any) -> Any:
    """Recursively unwrap tuples and MappingProxyType back to plain lists and dicts."""
    if isinstance(val, (MappingProxyType, dict)):
        return {k: _unwrap_immutable(v) for k, v in val.items()}
    elif isinstance(val, (tuple, list)):
        return [_unwrap_immutable(item) for item in val]
    return val


# ---------------------------------------------------------------------------
# Immutable COP Data Models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OperationalAlertView:
    """Deeply immutable read model for a single DomainAlert."""
    alert_id: str
    zone: str
    primary_class: Optional[str]
    risk_level: str
    risk_score: Optional[float]
    confidence: float
    status: str
    is_expired: bool
    valid_until: str
    created_at: Optional[str]
    received_at: str
    participating_sources: tuple[str, ...]
    supporting_event_ids: tuple[str, ...]
    contradicting_event_ids: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    has_contradicting_evidence: bool
    has_missing_evidence: bool
    spatial_estimate: Optional[MappingProxyType[str, Any]]
    upstream_evidence_hash: Optional[str]
    linked_recommendation_id: Optional[str]

    def to_dict(self) -> dict[str, Any]:
        """Convert view to serializable dictionary."""
        return {
            "alert_id": self.alert_id,
            "zone": self.zone,
            "primary_class": self.primary_class,
            "risk_level": self.risk_level,
            "risk_score": self.risk_score,
            "confidence": self.confidence,
            "status": self.status,
            "is_expired": self.is_expired,
            "valid_until": self.valid_until,
            "created_at": self.created_at,
            "received_at": self.received_at,
            "participating_sources": list(self.participating_sources),
            "supporting_event_ids": list(self.supporting_event_ids),
            "contradicting_event_ids": list(self.contradicting_event_ids),
            "missing_evidence": list(self.missing_evidence),
            "has_contradicting_evidence": self.has_contradicting_evidence,
            "has_missing_evidence": self.has_missing_evidence,
            "spatial_estimate": _unwrap_immutable(self.spatial_estimate),
            "upstream_evidence_hash": self.upstream_evidence_hash,
            "linked_recommendation_id": self.linked_recommendation_id,
        }


@dataclass(frozen=True)
class ApprovalDecisionView:
    """Deeply immutable read model for an operator decision."""
    decision_id: str
    recommendation_id: str
    operator_id: str
    role: str
    decision: str
    reason: str
    signed_at: str
    committed_at: str
    audit_ref: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "recommendation_id": self.recommendation_id,
            "operator_id": self.operator_id,
            "role": self.role,
            "decision": self.decision,
            "reason": self.reason,
            "signed_at": self.signed_at,
            "committed_at": self.committed_at,
            "audit_ref": self.audit_ref,
        }


@dataclass(frozen=True)
class InvalidationSummaryView:
    """Deeply immutable summary of an invalidation event."""
    invalidation_reason: str
    invalidated_at: str
    previous_operator_id: str
    previous_decision_id: str
    original_evidence_hash: str
    new_evidence_hash: Optional[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "invalidation_reason": self.invalidation_reason,
            "invalidated_at": self.invalidated_at,
            "previous_operator_id": self.previous_operator_id,
            "previous_decision_id": self.previous_decision_id,
            "original_evidence_hash": self.original_evidence_hash,
            "new_evidence_hash": self.new_evidence_hash,
        }


@dataclass(frozen=True)
class OperationalRecommendationView:
    """Deeply immutable read model for a recommendation."""
    recommendation_id: str
    proposed_task: str
    status: str
    rationale: str
    policy_version: str
    valid_until: str
    is_expired: bool
    created_at: Optional[str]
    evidence_hash: str
    upstream_evidence_hashes: tuple[str, ...]
    linked_alert_ids: tuple[str, ...]
    zones: tuple[str, ...]
    highest_risk_level: str
    approval_decision: Optional[ApprovalDecisionView]
    invalidation_count: int
    last_invalidation: Optional[InvalidationSummaryView]

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommendation_id": self.recommendation_id,
            "proposed_task": self.proposed_task,
            "status": self.status,
            "rationale": self.rationale,
            "policy_version": self.policy_version,
            "valid_until": self.valid_until,
            "is_expired": self.is_expired,
            "created_at": self.created_at,
            "evidence_hash": self.evidence_hash,
            "upstream_evidence_hashes": list(self.upstream_evidence_hashes),
            "linked_alert_ids": list(self.linked_alert_ids),
            "zones": list(self.zones),
            "highest_risk_level": self.highest_risk_level,
            "approval_decision": self.approval_decision.to_dict() if self.approval_decision else None,
            "invalidation_count": self.invalidation_count,
            "last_invalidation": self.last_invalidation.to_dict() if self.last_invalidation else None,
        }


@dataclass(frozen=True)
class ZoneOperationalSummary:
    """Deeply immutable summary aggregated by operational zone."""
    zone_id: str
    active_alert_count: int
    total_alert_count: int
    max_risk_level: str
    max_risk_score: Optional[float]
    pending_recommendation_count: int
    approved_recommendation_count: int
    alert_ids: tuple[str, ...]
    recommendation_ids: tuple[str, ...]
    participating_sources: tuple[str, ...]
    has_contradictions: bool
    has_missing_evidence: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "zone_id": self.zone_id,
            "active_alert_count": self.active_alert_count,
            "total_alert_count": self.total_alert_count,
            "max_risk_level": self.max_risk_level,
            "max_risk_score": self.max_risk_score,
            "pending_recommendation_count": self.pending_recommendation_count,
            "approved_recommendation_count": self.approved_recommendation_count,
            "alert_ids": list(self.alert_ids),
            "recommendation_ids": list(self.recommendation_ids),
            "participating_sources": list(self.participating_sources),
            "has_contradictions": self.has_contradictions,
            "has_missing_evidence": self.has_missing_evidence,
        }


@dataclass(frozen=True)
class EvidenceLineageView:
    """Deeply immutable view of evidence lineage for a recommendation."""
    recommendation_id: str
    recommendation_evidence_hash: str
    constituent_alerts: tuple[MappingProxyType[str, Any], ...]
    participating_sources: tuple[str, ...]
    supporting_events: tuple[str, ...]
    contradicting_events: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    lineage_intact: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommendation_id": self.recommendation_id,
            "recommendation_evidence_hash": self.recommendation_evidence_hash,
            "constituent_alerts": _unwrap_immutable(self.constituent_alerts),
            "participating_sources": list(self.participating_sources),
            "supporting_events": list(self.supporting_events),
            "contradicting_events": list(self.contradicting_events),
            "missing_evidence": list(self.missing_evidence),
            "lineage_intact": self.lineage_intact,
        }


@dataclass(frozen=True)
class CentralOperationalPicture:
    """Deeply immutable root snapshot of the operational picture."""
    snapshot_id: str
    generated_at: str
    system_status: str                      # "OPERATIONAL" or "QUARANTINED"
    quarantine_errors: tuple[str, ...]
    zones: MappingProxyType[str, ZoneOperationalSummary]
    active_alerts: tuple[OperationalAlertView, ...]
    pending_recommendations: tuple[OperationalRecommendationView, ...]
    approved_recommendations: tuple[OperationalRecommendationView, ...]
    rejected_recommendations: tuple[OperationalRecommendationView, ...]
    invalidated_recommendations: tuple[OperationalRecommendationView, ...]
    expired_recommendations: tuple[OperationalRecommendationView, ...]
    historic_alerts: tuple[OperationalAlertView, ...]
    recent_activity: tuple[MappingProxyType[str, Any], ...]
    counts: MappingProxyType[str, int]
    audit_ledger_valid: bool

    def to_dict(self) -> dict[str, Any]:
        """Convert entire snapshot to deeply serializable dictionary."""
        return {
            "snapshot_id": self.snapshot_id,
            "generated_at": self.generated_at,
            "system_status": self.system_status,
            "quarantine_errors": list(self.quarantine_errors),
            "zones": {k: v.to_dict() for k, v in self.zones.items()},
            "active_alerts": [a.to_dict() for a in self.active_alerts],
            "pending_recommendations": [r.to_dict() for r in self.pending_recommendations],
            "approved_recommendations": [r.to_dict() for r in self.approved_recommendations],
            "rejected_recommendations": [r.to_dict() for r in self.rejected_recommendations],
            "invalidated_recommendations": [r.to_dict() for r in self.invalidated_recommendations],
            "expired_recommendations": [r.to_dict() for r in self.expired_recommendations],
            "historic_alerts": [a.to_dict() for a in self.historic_alerts],
            "recent_activity": _unwrap_immutable(self.recent_activity),
            "counts": dict(self.counts),
            "audit_ledger_valid": self.audit_ledger_valid,
        }

    def export_cop_envelope(self, producer_id: str = "module-4-cop-service") -> EventEnvelope:
        """Export snapshot wrapped in a standard RFC 4122 compliant EventEnvelope."""
        return EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="CentralOperationalPicture",
            schema_version="1.0.0",
            run_id=str(uuid.uuid4()),
            producer=producer_id,
            produced_at=self.generated_at,
            correlation_id=self.snapshot_id,
            causation_id=self.snapshot_id,
            payload=self.to_dict(),
        )


# ---------------------------------------------------------------------------
# Central Operational Picture Query Service
# ---------------------------------------------------------------------------

class CentralOperationalPictureService:
    """Read-only query service consolidating the Central Operational Picture.

    Operates purely through ApprovalStorageProtocol to maintain complete symmetry
    between InMemoryApprovalStorage and SQLiteApprovalStorage.
    """

    def __init__(
        self,
        storage: ApprovalStorageProtocol,
        service: Optional[Any] = None,
    ) -> None:
        self.storage = storage
        self.service = service

    def _check_system_integrity(self) -> tuple[str, bool, tuple[str, ...]]:
        """Evaluate ledger integrity and quarantine state."""
        # 1. If service reference exists and is explicitly quarantined
        if self.service is not None and getattr(self.service, "is_quarantined", False):
            reason = getattr(self.service, "quarantine_reason", "Service in safe quarantine")
            errors = tuple(reason.splitlines()) if reason else ("Service quarantined",)
            return "QUARANTINED", False, errors

        # 2. Otherwise verify stored audit ledger directly
        entries = self.storage.get_audit_entries()
        ver_result = verify_audit_ledger(entries)
        if not ver_result.is_valid:
            return "QUARANTINED", False, tuple(ver_result.errors)

        return "OPERATIONAL", True, ()

    def get_operational_picture(
        self,
        *,
        reference_time_iso: Optional[str] = None,
        zone_filter: Optional[str] = None,
    ) -> CentralOperationalPicture:
        """Generate a complete, deeply immutable Central Operational Picture snapshot."""
        generated_at = _current_iso_timestamp()
        ref_dt = _parse_iso(reference_time_iso) if reference_time_iso else _parse_iso(generated_at)
        system_status, audit_valid, q_errors = self._check_system_integrity()

        # 1. Load authoritative data from storage protocol
        all_domain_alerts = self.storage.get_all_domain_alerts()
        all_recommendations = self.storage.get_all_recommendations()
        all_approvals = self.storage.get_all_approvals()
        all_invalidation_hist = self.storage.get_all_invalidation_history()
        all_alerts_by_rec = self.storage.get_all_alerts()
        audit_entries = self.storage.get_audit_entries()

        # Build reverse mapping: alert_id -> recommendation_id
        alert_to_rec: dict[str, str] = {}
        for rec_id, constituent_alerts in all_alerts_by_rec.items():
            for a in constituent_alerts:
                alert_to_rec[a.alert_id] = rec_id

        # Map decisions by decision_id to find original operator approval/rejection audit entry
        # (Subsequent invalidation entries share the decision_id and must not overwrite the original approval audit_ref)
        decision_audit_refs: dict[str, str] = {}
        for entry in audit_entries:
            if entry.decision in {"APPROVED", "REJECTED"}:
                if entry.decision_id not in decision_audit_refs:
                    decision_audit_refs[entry.decision_id] = entry.entry_hash
            elif entry.decision_id not in decision_audit_refs:
                decision_audit_refs[entry.decision_id] = entry.entry_hash

        # 2. Project Alert Views
        active_alerts_list: list[OperationalAlertView] = []
        historic_alerts_list: list[OperationalAlertView] = []
        zone_alerts_map: dict[str, list[OperationalAlertView]] = {}

        for alert_id, alert in all_domain_alerts.items():
            zone = alert.zone if alert.zone and alert.zone.strip() else "UNASSIGNED_ZONE"
            if zone_filter and zone != zone_filter:
                continue

            is_exp = _evaluate_is_expired(alert.valid_until, ref_dt)
            spatial_proxy = _to_immutable_mapping(alert.spatial_estimate)
            has_contra = bool(alert.contradicting_event_ids)
            has_miss = bool(alert.missing_evidence)
            linked_rec_id = alert_to_rec.get(alert.alert_id)

            status_str = alert.status or "ACTIVE"

            alert_view = OperationalAlertView(
                alert_id=alert.alert_id,
                zone=zone,
                primary_class=alert.primary_class,
                risk_level=alert.risk_level.upper() if alert.risk_level else "UNKNOWN",
                risk_score=alert.risk_score,
                confidence=alert.confidence,
                status=status_str,
                is_expired=is_exp,
                valid_until=alert.valid_until,
                created_at=alert.created_at,
                received_at=alert.created_at or generated_at,
                participating_sources=tuple(alert.participating_sources or []),
                supporting_event_ids=tuple(alert.supporting_event_ids or []),
                contradicting_event_ids=tuple(alert.contradicting_event_ids or []),
                missing_evidence=tuple(alert.missing_evidence or []),
                has_contradicting_evidence=has_contra,
                has_missing_evidence=has_miss,
                spatial_estimate=spatial_proxy,
                upstream_evidence_hash=alert.evidence_hash,
                linked_recommendation_id=linked_rec_id,
            )

            zone_alerts_map.setdefault(zone, []).append(alert_view)

            # Classify into active vs historic
            if status_str.upper() in {"DOWNGRADED", "SUPERSEDED", "EXPIRED", "INVALIDATED"} or is_exp:
                historic_alerts_list.append(alert_view)
            else:
                active_alerts_list.append(alert_view)

        # 3. Project Recommendation Views
        pending_recs_list: list[OperationalRecommendationView] = []
        approved_recs_list: list[OperationalRecommendationView] = []
        rejected_recs_list: list[OperationalRecommendationView] = []
        invalidated_recs_list: list[OperationalRecommendationView] = []
        expired_recs_list: list[OperationalRecommendationView] = []

        zone_recs_map: dict[str, list[str]] = {}

        for rec_id, rec in all_recommendations.items():
            is_rec_exp = _evaluate_is_expired(rec.valid_until, ref_dt)
            rec_alerts = all_alerts_by_rec.get(rec_id, [])
            linked_aids = tuple(rec.alert_ids or [a.alert_id for a in rec_alerts])

            # Collect zones and risk levels from constituent alerts
            rec_zones = sorted(list({(a.zone if a.zone and a.zone.strip() else "UNASSIGNED_ZONE") for a in rec_alerts}))
            if not rec_zones:
                rec_zones = ["UNASSIGNED_ZONE"]

            for z in rec_zones:
                zone_recs_map.setdefault(z, []).append(rec_id)

            if zone_filter and zone_filter not in rec_zones:
                continue

            highest_risk = _get_max_risk_level(a.risk_level for a in rec_alerts)

            # Invalidation details
            inv_records = all_invalidation_hist.get(rec_id, [])
            last_inv_view: Optional[InvalidationSummaryView] = None
            if inv_records:
                latest_inv = inv_records[-1]
                last_inv_view = InvalidationSummaryView(
                    invalidation_reason=latest_inv.invalidation_reason,
                    invalidated_at=latest_inv.invalidated_at,
                    previous_operator_id=latest_inv.previous_approval.operator_id,
                    previous_decision_id=latest_inv.previous_approval.decision_id,
                    original_evidence_hash=latest_inv.original_evidence_hash,
                    new_evidence_hash=latest_inv.new_evidence_hash,
                )

            # Approval decision details
            app_decision = all_approvals.get(rec_id)
            app_decision_view: Optional[ApprovalDecisionView] = None
            if app_decision:
                app_decision_view = ApprovalDecisionView(
                    decision_id=app_decision.decision_id,
                    recommendation_id=app_decision.recommendation_id,
                    operator_id=app_decision.operator_id,
                    role=app_decision.role,
                    decision=app_decision.decision,
                    reason=app_decision.reason,
                    signed_at=app_decision.signed_at,
                    committed_at=app_decision.signed_at,
                    audit_ref=decision_audit_refs.get(app_decision.decision_id, "GENESIS"),
                )

            rec_view = OperationalRecommendationView(
                recommendation_id=rec.recommendation_id,
                proposed_task=rec.proposed_task,
                status=rec.status,
                rationale=rec.rationale,
                policy_version=rec.policy_version,
                valid_until=rec.valid_until,
                is_expired=is_rec_exp,
                created_at=getattr(rec, "created_at", None),
                evidence_hash=rec.evidence_hash,
                upstream_evidence_hashes=tuple(rec.upstream_evidence_hashes or []),
                linked_alert_ids=linked_aids,
                zones=tuple(rec_zones),
                highest_risk_level=highest_risk,
                approval_decision=app_decision_view,
                invalidation_count=len(inv_records),
                last_invalidation=last_inv_view,
            )

            # Categorize recommendation status
            if rec.status == RecommendationStatus.APPROVED.value:
                approved_recs_list.append(rec_view)
            elif rec.status == RecommendationStatus.REJECTED.value:
                rejected_recs_list.append(rec_view)
            elif rec.status == RecommendationStatus.INVALIDATED.value:
                invalidated_recs_list.append(rec_view)
            elif rec.status == RecommendationStatus.EXPIRED.value:
                expired_recs_list.append(rec_view)
            elif rec.status == RecommendationStatus.PENDING_REVIEW.value:
                if is_rec_exp:
                    expired_recs_list.append(rec_view)
                else:
                    pending_recs_list.append(rec_view)
            else:
                # Fallback for draft or other states
                if is_rec_exp:
                    expired_recs_list.append(rec_view)
                else:
                    pending_recs_list.append(rec_view)

        # 4. Project Zone Summaries
        all_zone_names = set(zone_alerts_map.keys()) | set(zone_recs_map.keys())
        if zone_filter:
            all_zone_names = {zone_filter}

        zones_dict: dict[str, ZoneOperationalSummary] = {}
        for z_name in sorted(all_zone_names):
            z_alerts = zone_alerts_map.get(z_name, [])
            z_active_alerts = [a for a in z_alerts if a in active_alerts_list]
            z_rec_ids = sorted(list(set(zone_recs_map.get(z_name, []))))

            # Risk calculation
            active_risks = [a.risk_level for a in z_active_alerts]
            max_risk = _get_max_risk_level(active_risks) if active_risks else _get_max_risk_level(a.risk_level for a in z_alerts)
            scores = [a.risk_score for a in z_active_alerts if a.risk_score is not None]
            max_score = max(scores) if scores else None

            # Participating sources
            p_sources = set()
            for a in z_alerts:
                p_sources.update(a.participating_sources)

            # Counts for recommendations in zone
            pending_in_zone = sum(1 for r in pending_recs_list if z_name in r.zones)
            approved_in_zone = sum(1 for r in approved_recs_list if z_name in r.zones)

            has_contra = any(a.has_contradicting_evidence for a in z_alerts)
            has_miss = any(a.has_missing_evidence for a in z_alerts)

            zones_dict[z_name] = ZoneOperationalSummary(
                zone_id=z_name,
                active_alert_count=len(z_active_alerts),
                total_alert_count=len(z_alerts),
                max_risk_level=max_risk,
                max_risk_score=max_score,
                pending_recommendation_count=pending_in_zone,
                approved_recommendation_count=approved_in_zone,
                alert_ids=tuple(a.alert_id for a in z_alerts),
                recommendation_ids=tuple(z_rec_ids),
                participating_sources=tuple(sorted(p_sources)),
                has_contradictions=has_contra,
                has_missing_evidence=has_miss,
            )

        # 5. Project Recent Activity Feed from Audit Entries
        recent_activity_list: list[MappingProxyType[str, Any]] = []
        for entry in reversed(audit_entries[-50:]):
            recent_activity_list.append(
                MappingProxyType({
                    "sequence_number": entry.sequence_number,
                    "operator_id": entry.operator_id,
                    "role": entry.role,
                    "decision": entry.decision,
                    "timestamp": entry.timestamp,
                    "recommendation_id": entry.recommendation_id,
                    "decision_id": entry.decision_id,
                    "state_transition": entry.state_transition,
                    "reason": entry.reason,
                    "entry_hash": entry.entry_hash,
                })
            )

        # 6. Compute Root Metrics
        counts_dict = {
            "total_alerts": len(all_domain_alerts),
            "active_alerts": len(active_alerts_list),
            "historic_alerts": len(historic_alerts_list),
            "pending_recommendations": len(pending_recs_list),
            "approved_recommendations": len(approved_recs_list),
            "rejected_recommendations": len(rejected_recs_list),
            "invalidated_recommendations": len(invalidated_recs_list),
            "expired_recommendations": len(expired_recs_list),
            "total_recommendations": len(all_recommendations),
            "audit_entry_count": len(audit_entries),
        }

        return CentralOperationalPicture(
            snapshot_id=str(uuid.uuid4()),
            generated_at=generated_at,
            system_status=system_status,
            quarantine_errors=q_errors,
            zones=MappingProxyType(zones_dict),
            active_alerts=tuple(active_alerts_list),
            pending_recommendations=tuple(pending_recs_list),
            approved_recommendations=tuple(approved_recs_list),
            rejected_recommendations=tuple(rejected_recs_list),
            invalidated_recommendations=tuple(invalidated_recs_list),
            expired_recommendations=tuple(expired_recs_list),
            historic_alerts=tuple(historic_alerts_list),
            recent_activity=tuple(recent_activity_list),
            counts=MappingProxyType(counts_dict),
            audit_ledger_valid=audit_valid,
        )

    def get_zone_summaries(
        self,
        *,
        reference_time_iso: Optional[str] = None,
    ) -> MappingProxyType[str, ZoneOperationalSummary]:
        """Retrieve zone threat and count summaries."""
        cop = self.get_operational_picture(reference_time_iso=reference_time_iso)
        return cop.zones

    def get_active_alerts(
        self,
        *,
        zone: Optional[str] = None,
        reference_time_iso: Optional[str] = None,
    ) -> tuple[OperationalAlertView, ...]:
        """Retrieve current active, unexpired DomainAlert views."""
        cop = self.get_operational_picture(
            reference_time_iso=reference_time_iso,
            zone_filter=zone,
        )
        return cop.active_alerts

    def get_recommendation_views(
        self,
        *,
        status: Optional[str] = None,
        reference_time_iso: Optional[str] = None,
    ) -> tuple[OperationalRecommendationView, ...]:
        """Retrieve recommendation views filtered optionally by status."""
        cop = self.get_operational_picture(reference_time_iso=reference_time_iso)
        if status == RecommendationStatus.PENDING_REVIEW.value:
            return cop.pending_recommendations
        elif status == RecommendationStatus.APPROVED.value:
            return cop.approved_recommendations
        elif status == RecommendationStatus.REJECTED.value:
            return cop.rejected_recommendations
        elif status == RecommendationStatus.INVALIDATED.value:
            return cop.invalidated_recommendations
        elif status == RecommendationStatus.EXPIRED.value:
            return cop.expired_recommendations

        # If no status filter, return all recommendations combined
        all_recs = (
            cop.pending_recommendations
            + cop.approved_recommendations
            + cop.rejected_recommendations
            + cop.invalidated_recommendations
            + cop.expired_recommendations
        )
        return all_recs

    def get_evidence_lineage(self, recommendation_id: str) -> Optional[EvidenceLineageView]:
        """Retrieve cryptographic evidence lineage for a recommendation."""
        rec = self.storage.get_recommendation(recommendation_id)
        if rec is None:
            return None

        constituent_alerts = self.storage.get_alerts_for_recommendation(recommendation_id)

        p_sources = set()
        s_events = []
        c_events = []
        m_evidence = []
        constituent_list: list[MappingProxyType[str, Any]] = []

        for a in constituent_alerts:
            p_sources.update(a.participating_sources or [])
            s_events.extend(a.supporting_event_ids or [])
            c_events.extend(a.contradicting_event_ids or [])
            m_evidence.extend(a.missing_evidence or [])
            constituent_list.append(
                MappingProxyType({
                    "alert_id": a.alert_id,
                    "evidence_hash": a.evidence_hash,
                    "status": a.status or "ACTIVE",
                    "risk_level": a.risk_level,
                    "confidence": a.confidence,
                })
            )

        # Lineage integrity check: recompute evidence hash over constituent alerts
        if not constituent_alerts:
            lineage_intact = False
        else:
            try:
                recomputed_hash = compute_evidence_hash(constituent_alerts)
                lineage_intact = (recomputed_hash == rec.evidence_hash)
            except Exception:
                lineage_intact = False

        return EvidenceLineageView(
            recommendation_id=rec.recommendation_id,
            recommendation_evidence_hash=rec.evidence_hash,
            constituent_alerts=tuple(constituent_list),
            participating_sources=tuple(sorted(p_sources)),
            supporting_events=tuple(s_events),
            contradicting_events=tuple(c_events),
            missing_evidence=tuple(m_evidence),
            lineage_intact=lineage_intact,
        )

    def get_recent_activity(self, limit: int = 50) -> tuple[MappingProxyType[str, Any], ...]:
        """Retrieve recent audit activity timeline in reverse chronological order."""
        entries = self.storage.get_audit_entries()
        selected = entries[-limit:] if limit > 0 else entries
        result = []
        for entry in reversed(selected):
            result.append(
                MappingProxyType({
                    "sequence_number": entry.sequence_number,
                    "operator_id": entry.operator_id,
                    "role": entry.role,
                    "decision": entry.decision,
                    "timestamp": entry.timestamp,
                    "recommendation_id": entry.recommendation_id,
                    "decision_id": entry.decision_id,
                    "state_transition": entry.state_transition,
                    "reason": entry.reason,
                    "entry_hash": entry.entry_hash,
                })
            )
        return tuple(result)

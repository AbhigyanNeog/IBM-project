"""Approval Service Coordinator for Module 4 (Global/Central AI).

Coordinates:
- Ingestion of DomainAlert events and deterministic Recommendation generation
- Human ApprovalDecision ingestion, validation, and state machine transition
- Emission of DecisionStatus events with cryptographic audit references
- Tamper-evident, append-only audit trail logging for all decision attempts
- Invalidation handling when evidence or context changes
- STRICT NON-EXECUTION: Never executes or triggers any operational action.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional, Sequence, Union

from services.approval.audit import (
    AuditEntry,
    AuditIntegrityError,
    AuditLedger,
    AuditVerificationResult,
    verify_audit_ledger,
)
from services.approval.auth import (
    ConfigurableAuthorizationPolicy,
    RolePermission,
)
from services.approval.contracts import (
    ApprovalDecision,
    DecisionStatus,
    DecisionType,
    DomainAlert,
    EventEnvelope,
    Recommendation,
    RecommendationStatus,
    ServiceHealth,
    ServiceHealthState,
)
from services.approval.engine import (
    ResourceConstraints,
    rank_and_generate_recommendation,
)
from services.approval.evidence import (
    compute_evidence_hash,
    verify_module3_evidence_hash,
)
from services.approval.invalidation import (
    InvalidationDetector,
    InvalidationRecord,
    InvalidationResult,
)
from services.approval.storage import (
    ApprovalStorageProtocol,
    InMemoryApprovalStorage,
)
from services.approval.validator import (
    ApprovalValidator,
    ValidationResult,
)


def _current_iso_timestamp() -> str:
    """Generate current UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class ApprovalService:
    """Central AI Approval Service coordinator for Module 4."""

    def __init__(
        self,
        *,
        storage: Optional[ApprovalStorageProtocol] = None,
        safe_quarantine: bool = False,
        auth_policy: Optional[ConfigurableAuthorizationPolicy] = None,
        policy_version: str = "1.0.0",
        producer_id: str = "module-4-approval-service",
        constraints: Optional[ResourceConstraints] = None,
    ) -> None:
        self.policy_version = policy_version
        self.producer_id = producer_id
        self.constraints = constraints or ResourceConstraints()
        self.safe_quarantine = safe_quarantine
        self.is_quarantined = False
        self.quarantine_reason: Optional[str] = None
        self.start_time: datetime = datetime.now(timezone.utc)

        # Storage backend (defaults to InMemoryApprovalStorage for legacy tests)
        self.storage: ApprovalStorageProtocol = storage or InMemoryApprovalStorage()
        self.storage.initialize()

        # Authorization, validation, and invalidation engines
        self.auth_policy = auth_policy or ConfigurableAuthorizationPolicy(default_allow=True)
        self.validator = ApprovalValidator(auth_policy=self.auth_policy)
        self.invalidation_detector = InvalidationDetector()
        self.audit_ledger = AuditLedger()

        # In-memory stores (synced with storage)
        self._recommendations: dict[str, Recommendation] = {}
        self._alerts: dict[str, list[DomainAlert]] = {}
        self._approvals: dict[str, ApprovalDecision] = {}

        # Restore state and verify audit ledger on startup
        self._recover_state()

    def _check_quarantine(self) -> None:
        """Enforce safe quarantine if integrity verification failed on startup."""
        if self.is_quarantined:
            raise AuditIntegrityError(
                f"ApprovalService is in safe quarantine due to integrity failure: {self.quarantine_reason}"
            )

    def _recover_state(self) -> None:
        """Hydrate state from storage and verify audit ledger integrity on startup."""
        stored_entries = self.storage.get_audit_entries()
        if stored_entries:
            ver_result = verify_audit_ledger(stored_entries)
            if not ver_result.is_valid:
                err_msg = f"Audit ledger integrity failure on startup: {ver_result.errors}"
                if self.safe_quarantine:
                    self.is_quarantined = True
                    self.quarantine_reason = err_msg
                else:
                    raise AuditIntegrityError(err_msg, errors=ver_result.errors)
            self.audit_ledger = AuditLedger(stored_entries)
        else:
            self.audit_ledger = AuditLedger()

        # Restore processed decision IDs for replay prevention
        processed_ids = self.storage.load_processed_decision_ids()
        self.validator.processed_decision_ids.update(processed_ids)

        # Restore recommendations and alerts
        self._recommendations = self.storage.get_all_recommendations()
        self._alerts = self.storage.get_all_alerts()

        # Restore approvals
        self._approvals = self.storage.get_all_approvals()

        # Restore invalidation history
        all_inv = self.storage.get_all_invalidation_history()
        for rec_id, records in all_inv.items():
            self.invalidation_detector._history[rec_id] = list(records)

    def get_recommendation(self, recommendation_id: str) -> Optional[Recommendation]:
        """Retrieve active recommendation by ID."""
        return self._recommendations.get(recommendation_id)

    def process_domain_alert(
        self,
        envelope: Union[EventEnvelope, list[dict[str, Any]], dict[str, Any], DomainAlert],
        *,
        reference_time_iso: Optional[str] = None,
    ) -> EventEnvelope:
        """Process incoming DomainAlert envelope and produce a Recommendation envelope.

        Supports:
        - EventEnvelope wrapping a DomainAlert dict, an alerts list, or a bare list of alerts
        - Bare list[dict] of DomainAlerts (as returned by Module 3 REST API)
        - Raw dict (single alert or {"alerts": [...]})
        - Direct DomainAlert instance

        - Binds ordered evidence to compute evidence_hash.
        - Generates ranked deterministic Recommendation.
        - Status set to 'Pending Review'.
        - Emits EventEnvelope containing Recommendation.
        - Non-executable proposal only.
        """
        self._check_quarantine()

        # Extract payload and metadata based on input type
        if isinstance(envelope, EventEnvelope):
            payload = envelope.payload
            in_msg_id = envelope.message_id
            in_run_id = envelope.run_id
            in_corr_id = envelope.correlation_id
            in_causation_id = envelope.message_id
        elif isinstance(envelope, list):
            payload = envelope
            in_msg_id = str(uuid.uuid4())
            in_run_id = None
            in_corr_id = None
            in_causation_id = None
        elif isinstance(envelope, dict):
            if "payload" in envelope and isinstance(envelope.get("payload"), (dict, list)):
                payload = envelope["payload"]
                in_msg_id = str(envelope.get("message_id") or uuid.uuid4())
                in_run_id = envelope.get("run_id")
                in_corr_id = envelope.get("correlation_id")
                in_causation_id = envelope.get("message_id")
            else:
                payload = envelope
                in_msg_id = str(uuid.uuid4())
                in_run_id = None
                in_corr_id = None
                in_causation_id = None
        elif isinstance(envelope, DomainAlert):
            payload = envelope.to_dict()
            in_msg_id = str(uuid.uuid4())
            in_run_id = None
            in_corr_id = None
            in_causation_id = None
        else:
            raise ValueError(
                f"Unsupported input type for process_domain_alert: {type(envelope).__name__}. "
                f"Expected EventEnvelope, list[dict], dict, or DomainAlert."
            )

        # Parse alert(s) from payload
        alerts: list[DomainAlert] = []
        if isinstance(payload, list):
            if not payload:
                raise ValueError("Payload contains an empty alerts list.")
            for idx, item in enumerate(payload):
                if isinstance(item, DomainAlert):
                    alerts.append(item)
                elif isinstance(item, dict):
                    try:
                        alerts.append(DomainAlert.from_dict(item))
                    except (KeyError, TypeError, ValueError) as exc:
                        raise ValueError(f"Malformed alert data at index {idx} in list: {exc}") from exc
                else:
                    raise ValueError(
                        f"Malformed alert data at index {idx} in list: expected dict, got {type(item).__name__}."
                    )
        elif isinstance(payload, dict):
            if "alert_id" in payload:
                try:
                    alerts = [DomainAlert.from_dict(payload)]
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"Malformed DomainAlert data: {exc}") from exc
            elif "alerts" in payload and isinstance(payload["alerts"], list):
                if not payload["alerts"]:
                    raise ValueError("Payload contains an empty alerts collection.")
                for idx, item in enumerate(payload["alerts"]):
                    if isinstance(item, DomainAlert):
                        alerts.append(item)
                    elif isinstance(item, dict):
                        try:
                            alerts.append(DomainAlert.from_dict(item))
                        except (KeyError, TypeError, ValueError) as exc:
                            raise ValueError(f"Malformed alert data at index {idx} in alerts: {exc}") from exc
                    else:
                        raise ValueError(
                            f"Malformed alert data at index {idx} in alerts: expected dict, got {type(item).__name__}."
                        )
            else:
                raise ValueError("Payload does not contain valid DomainAlert data.")
        elif isinstance(payload, DomainAlert):
            alerts = [payload]
        else:
            raise ValueError("Payload does not contain valid DomainAlert data.")

        if not alerts:
            raise ValueError("Payload does not contain valid DomainAlert data.")

        # Deduplicate alerts within the batch by alert_id, preserving order
        deduped_alerts: list[DomainAlert] = []
        seen_alerts_by_id: dict[str, DomainAlert] = {}
        for a in alerts:
            if a.alert_id in seen_alerts_by_id:
                prev = seen_alerts_by_id[a.alert_id]
                if a == prev or a.to_dict() == prev.to_dict():
                    # Exactly identical duplicate in same batch: skip safely
                    continue
                else:
                    raise ValueError(
                        f"Batch contains conflicting DomainAlert objects with the same alert_id '{a.alert_id}'."
                    )
            seen_alerts_by_id[a.alert_id] = a
            deduped_alerts.append(a)
        alerts = deduped_alerts

        # Validate upstream alerts and verify evidence hashes if supplied
        for a in alerts:
            if a.status and a.status.upper() in {"EXPIRED", "SUPERSEDED", "INVALIDATED"}:
                raise ValueError(
                    f"Cannot process inactive upstream alert '{a.alert_id}' with status '{a.status}'."
                )
            is_valid_hash, hash_msg = verify_module3_evidence_hash(a)
            if not is_valid_hash:
                raise ValueError(
                    f"Invalid upstream evidence hash for alert '{a.alert_id}': {hash_msg}"
                )

        # Check if any incoming alert belongs to an existing approved recommendation whose evidence changed
        for a in alerts:
            for existing_rec in list(self._recommendations.values()):
                if (
                    existing_rec.status == RecommendationStatus.APPROVED.value
                    and a.alert_id in existing_rec.alert_ids
                ):
                    prev_alerts = (
                        self._alerts.get(existing_rec.recommendation_id)
                        or self.storage.get_alerts_for_recommendation(existing_rec.recommendation_id)
                    )
                    matching_prev = next((p for p in prev_alerts if p.alert_id == a.alert_id), None)
                    if matching_prev is not None and (
                        matching_prev.evidence_hash != a.evidence_hash
                        or matching_prev.confidence != a.confidence
                        or matching_prev.risk_level != a.risk_level
                        or matching_prev.risk_score != a.risk_score
                        or matching_prev.valid_until != a.valid_until
                        or matching_prev.status != a.status
                    ):
                        updated_rec_alerts = [
                            a if p.alert_id == a.alert_id else p for p in prev_alerts
                        ]
                        self.check_and_apply_invalidation(
                            existing_rec.recommendation_id,
                            current_alerts=updated_rec_alerts,
                        )

        # Deterministically generate recommendation
        recommendation = rank_and_generate_recommendation(
            alerts,
            policy_version=self.policy_version,
            constraints=self.constraints,
            reference_time_iso=reference_time_iso,
            status=RecommendationStatus.PENDING_REVIEW.value,
        )

        rec_id = recommendation.recommendation_id

        # Preserve existing terminal/approved recommendation states on duplicate ingestion
        existing_rec = self._recommendations.get(rec_id) or self.storage.get_recommendation(rec_id)
        if existing_rec is not None and existing_rec.status in {
            RecommendationStatus.APPROVED.value,
            RecommendationStatus.REJECTED.value,
            RecommendationStatus.COMPLETED.value,
            RecommendationStatus.EXPIRED.value,
            RecommendationStatus.INVALIDATED.value,
        }:
            effective_rec = existing_rec
        else:
            effective_rec = recommendation

        # Store in-memory state
        self._recommendations[rec_id] = effective_rec
        self._alerts[rec_id] = alerts

        # Persist alerts and recommendation atomically in storage
        self.storage.save_alerts_and_recommendation(
            alerts=alerts,
            recommendation=effective_rec,
            received_at=_current_iso_timestamp(),
        )

        # Wrap in outbound EventEnvelope using RFC 4122 compliant UUID
        effective_run_id = in_run_id or next((a.fusion_run_id for a in alerts if a.fusion_run_id), None) or str(uuid.uuid4())
        effective_corr_id = in_corr_id or effective_run_id
        effective_causation_id = in_causation_id or alerts[0].alert_id

        out_msg_id = str(uuid.uuid4())
        out_envelope = EventEnvelope(
            message_id=out_msg_id,
            message_type="Recommendation",
            schema_version="1.0.0",
            run_id=effective_run_id,
            producer=self.producer_id,
            produced_at=_current_iso_timestamp(),
            correlation_id=effective_corr_id,
            causation_id=effective_causation_id,
            payload=effective_rec.to_dict(),
        )

        return out_envelope

    def process_approval_decision(
        self,
        envelope: EventEnvelope,
        *,
        reference_time_iso: Optional[str] = None,
    ) -> EventEnvelope:
        """Process incoming ApprovalDecision envelope and emit DecisionStatus envelope.

        - Validates decision against active recommendation, evidence_hash, role, expiry, replay.
        - Transitions state strictly through the state machine.
        - Appends audit entry to AuditLedger for BOTH accepted and rejected attempts.
        - Sets audit_ref to the audit entry hash.
        - Emits EventEnvelope containing DecisionStatus.
        """
        self._check_quarantine()
        decision = ApprovalDecision.from_dict(envelope.payload)
        rec = self._recommendations.get(decision.recommendation_id)

        # Extract risk level from original alerts if available for role checks
        risk_level: Optional[str] = None
        if rec and rec.recommendation_id in self._alerts:
            alerts = self._alerts[rec.recommendation_id]
            if alerts:
                risk_level = max(a.risk_level for a in alerts)

        # Validate decision using existing validator
        validation_result: ValidationResult = self.validator.validate_and_apply(
            decision,
            rec,
            reference_time_iso=reference_time_iso,
            risk_level=risk_level,
        )

        committed_timestamp = _current_iso_timestamp()

        if validation_result.is_valid and validation_result.updated_recommendation is not None:
            updated_rec = validation_result.updated_recommendation
            old_status = rec.status if rec else "Pending Review"
            self._recommendations[decision.recommendation_id] = updated_rec

            if decision.decision == DecisionType.APPROVED.value:
                self._approvals[decision.recommendation_id] = decision

            transition_str = f"{old_status} -> {updated_rec.status}"
            status_outcome = updated_rec.status
            audit_decision = decision.decision
        else:
            # Decision attempt rejected
            current_status = rec.status if rec else "None"
            transition_str = f"{current_status} -> {current_status} (Attempt Rejected: {validation_result.reason})"
            status_outcome = "Rejected"
            audit_decision = f"{decision.decision}_REJECTED"

        # Record attempt in the append-only AuditLedger (Accepted and Rejected attempts)
        audit_entry: AuditEntry = self.audit_ledger.append_entry(
            operator_id=decision.operator_id,
            role=decision.role,
            decision=audit_decision,
            timestamp=decision.signed_at,
            recommendation_id=decision.recommendation_id,
            decision_id=decision.decision_id,
            evidence_hash=decision.evidence_hash,
            state_transition=transition_str,
            reason=validation_result.reason,
        )

        # Atomically commit decision, recommendation state transition, replay record, and audit entry
        is_accepted = validation_result.is_valid and (validation_result.updated_recommendation is not None)
        try:
            self.storage.commit_approval_decision(
                decision=decision,
                updated_recommendation=validation_result.updated_recommendation if is_accepted else None,
                audit_entry=audit_entry,
                is_accepted=is_accepted,
                received_at=committed_timestamp,
            )
        except Exception:
            # Revert in-memory state on transaction failure
            if self.audit_ledger._entries and self.audit_ledger._entries[-1] is audit_entry:
                self.audit_ledger._entries.pop()
            if is_accepted and rec:
                self._recommendations[decision.recommendation_id] = rec
                self._approvals.pop(decision.recommendation_id, None)
            raise

        # Construct DecisionStatus with schema-compliant UUID
        event_id = str(uuid.uuid4())
        decision_status = DecisionStatus(
            event_id=event_id,
            recommendation_id=decision.recommendation_id,
            decision_id=decision.decision_id,
            status=status_outcome,
            reason=validation_result.reason,
            committed_at=committed_timestamp,
            audit_ref=audit_entry.entry_hash,
        )

        out_msg_id = str(uuid.uuid4())
        out_envelope = EventEnvelope(
            message_id=out_msg_id,
            message_type="DecisionStatus",
            schema_version="1.0.0",
            run_id=envelope.run_id or str(uuid.uuid4()),
            producer=self.producer_id,
            produced_at=committed_timestamp,
            correlation_id=envelope.correlation_id or str(uuid.uuid4()),
            causation_id=envelope.message_id,
            payload=decision_status.to_dict(),
        )

        return out_envelope

    def check_and_apply_invalidation(
        self,
        recommendation_id: str,
        *,
        current_alerts: Optional[Sequence[DomainAlert]] = None,
        new_proposed_task: Optional[str] = None,
        new_rationale: Optional[str] = None,
        new_policy_version: Optional[str] = None,
        new_valid_until: Optional[str] = None,
        new_evidence_hash: Optional[str] = None,
        invalidated_at_iso: Optional[str] = None,
    ) -> InvalidationResult:
        """Evaluate and apply invalidation on an approved recommendation.

        - If invalidated, updates recommendation state to 'Invalidated'.
        - Preserves previous approval in InvalidationRecord.
        - Logs invalidation event into AuditLedger.
        """
        self._check_quarantine()
        rec = self._recommendations.get(recommendation_id)
        if rec is None:
            raise KeyError(f"Recommendation '{recommendation_id}' not found.")
        prev_rec = rec

        prev_approval = self._approvals.get(recommendation_id)
        if prev_approval is None:
            # If no stored approval, synthesize a minimal representation from rec
            prev_approval = ApprovalDecision(
                decision_id="DEC-UNKNOWN",
                recommendation_id=rec.recommendation_id,
                evidence_hash=rec.evidence_hash,
                operator_id="SYSTEM",
                role="UNKNOWN",
                decision="APPROVED",
                reason="Prior approval metadata not in local memory.",
                signed_at=_current_iso_timestamp(),
            )

        inv_result = self.invalidation_detector.check_and_apply_invalidation(
            rec,
            prev_approval,
            current_alerts=current_alerts,
            new_proposed_task=new_proposed_task,
            new_rationale=new_rationale,
            new_policy_version=new_policy_version,
            new_valid_until=new_valid_until,
            new_evidence_hash=new_evidence_hash,
            invalidated_at_iso=invalidated_at_iso,
        )

        if inv_result.is_invalidated:
            self._recommendations[recommendation_id] = inv_result.recommendation

            # Record invalidation in audit ledger
            audit_entry = self.audit_ledger.append_entry(
                operator_id=prev_approval.operator_id,
                role=prev_approval.role,
                decision="INVALIDATED",
                timestamp=inv_result.invalidation_record.invalidated_at if inv_result.invalidation_record else _current_iso_timestamp(),
                recommendation_id=recommendation_id,
                decision_id=prev_approval.decision_id,
                evidence_hash=inv_result.invalidation_record.new_evidence_hash or rec.evidence_hash if inv_result.invalidation_record else rec.evidence_hash,
                state_transition="Approved -> Invalidated",
                reason=inv_result.reason,
            )

            # Persist invalidation in storage with atomic rollback on failure
            if inv_result.invalidation_record is not None:
                try:
                    self.storage.record_invalidation(
                        invalidation_record=inv_result.invalidation_record,
                        updated_recommendation=inv_result.recommendation,
                        audit_entry=audit_entry,
                    )
                except Exception:
                    # Roll back in-memory recommendation state
                    self._recommendations[recommendation_id] = prev_rec
                    # Roll back in-memory audit ledger entry
                    if self.audit_ledger._entries and self.audit_ledger._entries[-1] is audit_entry:
                        self.audit_ledger._entries.pop()
                    # Roll back invalidation detector history
                    if (
                        recommendation_id in self.invalidation_detector._history
                        and self.invalidation_detector._history[recommendation_id]
                        and self.invalidation_detector._history[recommendation_id][-1] is inv_result.invalidation_record
                    ):
                        self.invalidation_detector._history[recommendation_id].pop()
                    raise

        return inv_result

    def reinitiate_review_cycle(self, recommendation_id: str) -> Recommendation:
        """Restart review cycle for an invalidated recommendation."""
        self._check_quarantine()
        rec = self._recommendations.get(recommendation_id)
        if rec is None:
            raise KeyError(f"Recommendation '{recommendation_id}' not found.")

        updated_rec = self.invalidation_detector.reinitiate_review_cycle(rec)
        self._recommendations[recommendation_id] = updated_rec
        self.storage.update_recommendation(updated_rec)
        return updated_rec

    def verify_audit(self) -> AuditVerificationResult:
        """Verify the integrity of the audit ledger."""
        return verify_audit_ledger(self.audit_ledger)

    def get_domain_alert(self, alert_id: str) -> Optional[DomainAlert]:
        """Retrieve stored domain alert by alert_id."""
        return self.storage.get_domain_alert(alert_id)

    def get_all_domain_alerts(self) -> dict[str, DomainAlert]:
        """Retrieve all stored domain alerts."""
        return self.storage.get_all_domain_alerts()

    def get_central_operational_picture(
        self,
        *,
        reference_time_iso: Optional[str] = None,
        zone_filter: Optional[str] = None,
    ) -> Any:
        """Query the Central Operational Picture snapshot."""
        from services.approval.cop import CentralOperationalPictureService
        cop_service = CentralOperationalPictureService(storage=self.storage, service=self)
        return cop_service.get_operational_picture(
            reference_time_iso=reference_time_iso,
            zone_filter=zone_filter,
        )

    def get_service_health(self) -> ServiceHealth:
        """Return standardized ServiceHealth contract without mutating approval or audit state."""
        uptime = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        state = ServiceHealthState.UNHEALTHY.value if self.is_quarantined else ServiceHealthState.HEALTHY.value

        details = {
            "quarantined": self.is_quarantined,
            "quarantine_reason": self.quarantine_reason,
            "uptime_seconds": round(uptime, 2),
            "recommendations_count": len(self._recommendations),
            "alerts_count": sum(len(a) for a in self._alerts.values()),
            "approvals_count": len(self._approvals),
            "storage_backend": self.storage.__class__.__name__,
            "non_execution_policy": "STRICTLY_ENFORCED",
        }

        return ServiceHealth(
            event_id=str(uuid.uuid4()),
            service_id=self.producer_id,
            state=state,
            version=self.policy_version,
            checked_at=_current_iso_timestamp(),
            details=details,
        )

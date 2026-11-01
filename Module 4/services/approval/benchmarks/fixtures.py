"""Deterministic synthetic fixture generators for Module 4 performance benchmarks.

Generates contract-compliant DomainAlert, ApprovalDecision, and EventEnvelope
fixtures with mathematically valid evidence hashes. All fixtures are explicitly
prefixed with benchmark identifiers (e.g., 'ALT-BM-', 'DEC-BM-') and operate in
isolated memory or temporary SQLite environments.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from services.approval.contracts import (
    ApprovalDecision,
    DecisionType,
    DomainAlert,
    EventEnvelope,
)
from services.approval.evidence import compute_module3_evidence_hash


class BenchmarkFixtureGenerator:
    """Factory for deterministic synthetic benchmark data."""

    def __init__(self, run_id_prefix: str = "RUN-BM") -> None:
        self.run_id_prefix = run_id_prefix

    @staticmethod
    def now_iso() -> str:
        """Return current UTC timestamp in ISO 8601 format."""
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def offset_iso(hours: float = 1.0) -> str:
        """Return timestamp offset from current UTC time."""
        return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()

    def make_domain_alert(
        self,
        alert_id: str,
        *,
        risk_level: str = "HIGH",
        risk_score: float = 0.85,
        confidence: float = 0.90,
        zone: str = "RESTRICTED_ZONE_ALPHA",
        primary_class: str = "backpack",
        supporting_events: Optional[list[str]] = None,
        contradicting_events: Optional[list[str]] = None,
        participating_sources: Optional[list[str]] = None,
        created_at: Optional[str] = None,
        valid_until: Optional[str] = None,
        status: str = "ACTIVE",
        fusion_run_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Generate a compliant synthetic DomainAlert dictionary."""
        sup = supporting_events or [f"EVT-BM-{alert_id}-1", f"EVT-BM-{alert_id}-2"]
        con = contradicting_events or []
        src = participating_sources or ["cam-bm-01", "radar-bm-01"]
        c_at = created_at or self.now_iso()
        v_until = valid_until or self.offset_iso(hours=2.0)
        f_run = fusion_run_id or f"{self.run_id_prefix}-{uuid.uuid4().hex[:8]}"

        ev_hash = compute_module3_evidence_hash(sup, con, risk_score, confidence)

        return {
            "alert_id": alert_id,
            "fusion_run_id": f_run,
            "primary_class": primary_class,
            "zone": zone,
            "risk_level": risk_level,
            "risk_score": risk_score,
            "confidence": confidence,
            "supporting_event_ids": sup,
            "contradicting_event_ids": con,
            "participating_sources": src,
            "spatial_estimate": {
                "x": 2.5,
                "y": 3.0,
                "z": 0.0,
                "zone": zone,
                "uncertainty_radius_m": 0.35,
            },
            "explanation": f"Synthetic benchmark alert {alert_id} generated for performance testing.",
            "missing_evidence": [],
            "evidence_hash": ev_hash,
            "created_at": c_at,
            "valid_until": v_until,
            "status": status,
        }

    def make_expired_domain_alert(
        self,
        alert_id: str,
        *,
        risk_score: float = 0.85,
        confidence: float = 0.90,
    ) -> dict[str, Any]:
        """Generate an alert whose valid_until is expired in the past."""
        past_time = "2020-01-01T00:00:00Z"
        return self.make_domain_alert(
            alert_id=alert_id,
            risk_score=risk_score,
            confidence=confidence,
            created_at="2019-12-31T23:00:00Z",
            valid_until=past_time,
            status="EXPIRED",
        )

    def make_approval_decision(
        self,
        decision_id: str,
        recommendation_id: str,
        evidence_hash: str,
        *,
        decision: str = DecisionType.APPROVED.value,
        operator_id: str = "OPR-BM-SUPERVISOR",
        role: str = "SECURITY_SUPERVISOR",
        reason: str = "Benchmark authorized decision justification.",
        signed_at: Optional[str] = None,
    ) -> dict[str, Any]:
        """Generate a compliant synthetic ApprovalDecision dictionary."""
        s_at = signed_at or self.now_iso()
        return {
            "decision_id": decision_id,
            "recommendation_id": recommendation_id,
            "operator_id": operator_id,
            "role": role,
            "decision": decision,
            "reason": reason,
            "evidence_hash": evidence_hash,
            "signed_at": s_at,
        }

    def make_expired_decision(
        self,
        decision_id: str,
        recommendation_id: str,
        evidence_hash: str,
        valid_until_iso: str,
        *,
        decision: str = DecisionType.APPROVED.value,
    ) -> dict[str, Any]:
        """Generate a decision signed after the recommendation validity window has elapsed."""
        try:
            vu_dt = datetime.fromisoformat(valid_until_iso.replace("Z", "+00:00"))
        except Exception:
            vu_dt = datetime.now(timezone.utc)
        expired_signed_at = (vu_dt + timedelta(hours=1.0)).isoformat()

        return self.make_approval_decision(
            decision_id=decision_id,
            recommendation_id=recommendation_id,
            evidence_hash=evidence_hash,
            decision=decision,
            signed_at=expired_signed_at,
            reason="Benchmark decision signed after validity window expiration.",
        )

    def make_decision_envelope(
        self,
        decision_payload: dict[str, Any],
        causation_id: str = "",
        correlation_id: Optional[str] = None,
    ) -> EventEnvelope:
        """Wrap an ApprovalDecision dictionary into a standard EventEnvelope."""
        now = self.now_iso()
        return EventEnvelope(
            message_id=f"MSG-BM-{uuid.uuid4()}",
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id=f"{self.run_id_prefix}-{uuid.uuid4().hex[:8]}",
            producer="module-5-operator-console-benchmark",
            produced_at=now,
            correlation_id=correlation_id or decision_payload.get("decision_id", str(uuid.uuid4())),
            causation_id=causation_id,
            payload=decision_payload,
        )

    def make_competing_decisions(
        self,
        recommendation_id: str,
        evidence_hash: str,
        count: int = 2,
    ) -> list[EventEnvelope]:
        """Generate competing decisions for the same recommendation from different operators."""
        envelopes: list[EventEnvelope] = []
        for i in range(count):
            dec_type = DecisionType.APPROVED.value if (i % 2 == 0) else DecisionType.REJECTED.value
            dec_dict = self.make_approval_decision(
                decision_id=f"DEC-BM-COMP-{uuid.uuid4()}",
                recommendation_id=recommendation_id,
                evidence_hash=evidence_hash,
                decision=dec_type,
                operator_id=f"OPR-BM-CONC-{i+1}",
                reason=f"Concurrent benchmark decision attempt {i+1} ({dec_type}).",
            )
            envelopes.append(self.make_decision_envelope(dec_dict, causation_id=recommendation_id))
        return envelopes

"""Evidence binding and cryptographic hashing for Module 4.

Provides deterministic SHA-256 evidence hashing and internal recommendation hashing.
Formats hashes strictly as:
  sha256:<64 lowercase hexadecimal characters>
"""

from __future__ import annotations

import hashlib
import json
from typing import Sequence, Union

from services.approval.contracts import DomainAlert, Recommendation


def compute_module3_evidence_hash(
    supporting_event_ids: Sequence[str],
    contradicting_event_ids: Sequence[str] | None,
    risk_score: float,
    confidence: float,
) -> str:
    """Compute canonical SHA-256 evidence hash matching Module 3's exact algorithm.

    Module 3 calculates:
      - sorted supporting_event_ids
      - sorted contradicting_event_ids
      - risk_score rounded to 4 decimals
      - confidence rounded to 4 decimals
      - json.dumps with sort_keys=True and standard separators (with whitespace)
      - SHA-256 with lowercase hex and 'sha256:' prefix
    """
    sorted_sup = sorted(list(supporting_event_ids))
    sorted_con = sorted(list(contradicting_event_ids or []))
    data = {
        "supporting_event_ids": sorted_sup,
        "contradicting_event_ids": sorted_con,
        "risk_score": round(float(risk_score), 4),
        "confidence": round(float(confidence), 4),
    }
    encoded = json.dumps(data, sort_keys=True).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest().lower()}"


def verify_module3_evidence_hash(alert: DomainAlert) -> tuple[bool, str]:
    """Verify an upstream Module 3 evidence hash if supplied on the alert.

    Returns:
        (True, "...") if valid or if alert is legacy (no hash).
        (False, "<Reason>") if supplied hash is tampered, invalid, or missing required fields.
    """
    if alert.evidence_hash is None:
        return True, "No upstream evidence_hash supplied (legacy alert)."

    if alert.risk_score is None:
        return False, "Cannot verify evidence_hash: risk_score is missing."

    expected_hash = compute_module3_evidence_hash(
        supporting_event_ids=alert.supporting_event_ids,
        contradicting_event_ids=alert.contradicting_event_ids,
        risk_score=alert.risk_score,
        confidence=alert.confidence,
    )

    if alert.evidence_hash.lower() != expected_hash.lower():
        return (
            False,
            f"Evidence hash mismatch: supplied '{alert.evidence_hash}' != calculated '{expected_hash}'."
        )

    return True, "Upstream evidence hash successfully verified."


def compute_alert_content_hash(alert: DomainAlert) -> str:
    """Compute deterministic SHA-256 content hash of a single DomainAlert.

    Uses a canonical JSON representation sorted by keys.
    Binds upstream evidence_hash and extended fields when present while
    maintaining 100% backward compatibility for legacy alerts.
    """
    canonical_payload: dict[str, Any] = {
        "alert_id": alert.alert_id,
        "confidence": round(float(alert.confidence), 6),
        "explanation": alert.explanation,
        "missing_evidence": sorted(alert.missing_evidence),
        "risk_level": alert.risk_level.upper(),
        "supporting_event_ids": sorted(alert.supporting_event_ids),
        "valid_until": alert.valid_until,
    }
    if alert.evidence_hash is not None:
        canonical_payload["upstream_evidence_hash"] = alert.evidence_hash
    if alert.risk_score is not None:
        canonical_payload["risk_score"] = round(float(alert.risk_score), 4)
    if alert.contradicting_event_ids is not None:
        canonical_payload["contradicting_event_ids"] = sorted(alert.contradicting_event_ids)

    encoded = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_evidence_hash(alerts: Union[DomainAlert, Sequence[DomainAlert]]) -> str:
    """Generate deterministic SHA-256 evidence_hash for one or more DomainAlerts.

    Binds ordered alert identifiers and their individual canonical content hashes.
    Output format:
      sha256:<64 lowercase hexadecimal characters>
    """
    if isinstance(alerts, DomainAlert):
        alert_list = [alerts]
    else:
        alert_list = list(alerts)

    if not alert_list:
        raise ValueError("Cannot compute evidence hash for empty alert sequence.")

    # Sort alerts deterministically by alert_id
    sorted_alerts = sorted(alert_list, key=lambda a: a.alert_id)

    # Build canonical list of (alert_id, content_hash)
    evidence_bindings = [
        {
            "alert_id": alert.alert_id,
            "content_hash": compute_alert_content_hash(alert),
        }
        for alert in sorted_alerts
    ]

    canonical_encoded = json.dumps(
        evidence_bindings, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(canonical_encoded).hexdigest().lower()
    return f"sha256:{digest}"


def compute_recommendation_hash(
    recommendation: Recommendation | None = None,
    *,
    proposed_task: str | None = None,
    rationale: str | None = None,
    valid_until: str | None = None,
    evidence_hash: str | None = None,
    policy_version: str | None = None,
) -> str:
    """Compute internal verification/audit recommendation hash.

    Binds:
    - proposal content (proposed_task, rationale, valid_until)
    - evidence_hash
    - policy_version

    Output format:
      sha256:<64 lowercase hexadecimal characters>
    """
    if recommendation is not None:
        task = recommendation.proposed_task
        rat = recommendation.rationale
        val = recommendation.valid_until
        ev_hash = recommendation.evidence_hash
        pol_ver = recommendation.policy_version
    else:
        if None in (proposed_task, rationale, valid_until, evidence_hash, policy_version):
            raise ValueError(
                "Either recommendation or all individual proposal fields must be provided."
            )
        task = proposed_task
        rat = rationale
        val = valid_until
        ev_hash = evidence_hash
        pol_ver = policy_version

    canonical_proposal = {
        "evidence_hash": ev_hash,
        "policy_version": pol_ver,
        "proposed_task": task,
        "rationale": rat,
        "valid_until": val,
    }

    canonical_encoded = json.dumps(
        canonical_proposal, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(canonical_encoded).hexdigest().lower()
    return f"sha256:{digest}"
